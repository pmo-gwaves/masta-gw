"""After telescope delivery: find FITS -> previous-night reference -> difference -> candidates."""
import argparse
from datetime import datetime
import json
import hashlib
import time
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from astropy.io import fits
from astropy.table import Table

from masta_images import find_fits, exposure_times, select_references, prepare_pair
from subtract_masta import analyze_pair


def plot_result(products, candidates, output):
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    for ax, name in zip(axes, ['science_matched', 'reference_matched', 'difference']):
        image = products[name]
        low, high = np.nanpercentile(image, [5, 99.5])
        ax.imshow(image, origin='lower', cmap='gray', vmin=low, vmax=high)
        ax.set_title(name)
        for row in candidates:
            ax.plot(row['x'], row['y'], 'o', ms=8, mfc='none', mec='red')
    fig.tight_layout()
    fig.savefig(output/'comparison.png', dpi=120)
    plt.close(fig)


def analyze(request_path, science_dir, reference_dir, output, trail_length=11.25, threshold=5):
    request = json.loads(request_path.read_text())
    if request['status'] != 'ready':
        raise ValueError('The GW request is not active with a sky map.')
    trigger = datetime.fromisoformat(request['trigger_utc'].replace('Z', '+00:00'))
    science_files = find_fits(science_dir)
    reference_files = find_fits(reference_dir)
    if not science_files:
        raise ValueError(f'No FITS images found in {science_dir}')
    sky_bytes = (request_path.parent/request['skymap_file']).read_bytes()
    if hashlib.sha256(sky_bytes).hexdigest() != request['skymap_sha256']:
        raise ValueError('Sky map changed; use the matching GW request.')
    output.mkdir(parents=True, exist_ok=False)
    (output/'skymap.fits').write_bytes(sky_bytes)
    (output/'request.json').write_text(json.dumps(request, indent=2)+'\n')
    summary, candidates = [], []
    for index, path in enumerate(science_files):
        header = fits.getheader(path)
        row = dict(science=str(path.resolve()), status='before_trigger')
        if exposure_times(header)[1] <= trigger:
            summary.append(row)
            continue
        references = select_references(header, reference_files, trigger)
        row.update(references=[str(p.resolve()) for p in references], status='missing_previous_night_reference')
        if not references:
            print(f'{path.name}: no overlapping previous-night reference.', flush=True)
            summary.append(row)
            continue
        science, reference, header, wcs = prepare_pair(path, references)
        products, peaks, diagnostics = analyze_pair(science, reference, wcs, trail_length, threshold)
        folder = output/f'{index:04d}_{path.stem}'
        folder.mkdir()
        product_header = wcs.to_header(relax=True)
        for name, image in products.items():
            product_header['BUNIT'] = '1' if name in ['snr', 'search_mask'] else 'ADU/s'
            fits.writeto(folder/f'{name}.fits', image, product_header)
        for peak in peaks:
            peak.update(science=str(path.resolve()))
        candidates.extend(peaks)
        (folder/'diagnostics.json').write_text(json.dumps(diagnostics, indent=2)+'\n')
        plot_result(products, peaks, folder)
        row.update(status='analyzed', products=str(folder.resolve()), **diagnostics)
        summary.append(row)
        print(f'{path.name}: {len(references)} reference images, {len(peaks)} residual candidates.', flush=True)
    columns = ['sign', 'x', 'y', 'ra_deg', 'dec_deg', 'snr', 'difference_flux', 'science']
    Table(rows=[[row[key] for key in columns] for row in candidates], names=columns,
          dtype=[int, int, int, float, float, float, float, 'U1024']).write(output/'candidates.csv', format='ascii.csv')
    result = dict(event_id=request['event_id'], request_id=request['request_id'], images=summary, candidate_detections=len(candidates),
                  scope='Residual candidates per exposure, not confirmed transients. No telescope commands, detector calibration, global false-alarm rate or limiting magnitude.')
    (output/'summary.json').write_text(json.dumps(result, indent=2)+'\n')
    print(f'Results: {output}/candidates.csv and summary.json', flush=True)
    return result


def wait_for_images(request_path, ready_file, output, trail_length=11.25, threshold=5):
    request = json.loads(request_path.read_text())
    if request['status'] != 'ready':
        raise ValueError('The GW request is not active with a sky map.')
    # Use a new output directory when the sky map or trigger changes.
    summary = output/'summary.json'
    if summary.exists() and json.loads(summary.read_text())['request_id'] == request['request_id']:
        print('This request was already analyzed; skipping.', flush=True)
        return
    print(f'Waiting for telescope completion signal: {ready_file}', flush=True)
    while True:
        current = json.loads(request_path.read_text())
        if current['status'] != 'ready' or current['request_id'] != request['request_id']:
            raise ValueError('GW request was changed or withdrawn while waiting; select the current request.')
        if ready_file.exists():
            delivery = json.loads(ready_file.read_text())
            if delivery['event_id'] == request['event_id'] and delivery['request_id'] == request['request_id']:
                break
        time.sleep(1)
    science_dir = ready_file.parent/delivery['science_dir']
    reference_dir = ready_file.parent/delivery['reference_dir']
    return analyze(request_path, science_dir, reference_dir, output, trail_length, threshold)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True, type=Path)
    parser.add_argument('--ready-file', required=True, type=Path, help='Telescope writes this JSON after all FITS are ready.')
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--trail-length', type=float, default=11.25, help='Approximate vertical drift length in image pixels.')
    parser.add_argument('--threshold', type=float, default=5, help='Local empirical SNR threshold.')
    args = parser.parse_args()
    wait_for_images(args.request, args.ready_file, args.output_dir, args.trail_length, args.threshold)


if __name__ == '__main__':
    main()
