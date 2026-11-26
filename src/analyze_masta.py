"""Analyze local FITS or a GW delivery: match references, subtract, save candidates."""
import argparse
import csv
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from astropy.io import fits
from astropy.wcs.wcs import NoConvergence, WcsError

from masta_images import exposure_times, find_fits, load_calibration, prepare_pair, select_references
from subtract_masta import analyze_pair


def analyze(request_path, science_dir, reference_dir, output, trail_length=11.25, threshold=5,
            *, trigger_utc=None, expected_request_id=None, calibration_paths=None):
    """Run the same analysis for either local files or a telescope delivery."""
    request = {}
    if request_path is not None:
        request = json.loads(request_path.read_text())
        if request['status'] != 'ready' or (expected_request_id and request['request_id'] != expected_request_id):
            raise ValueError('The GW request is no longer active with the delivered sky map.')
        skymap = (request_path.parent/request['skymap_file']).read_bytes()
        if hashlib.sha256(skymap).hexdigest() != request['skymap_sha256']:
            raise ValueError('Sky map changed. Use the matching GW request.')
        trigger_utc = request['trigger_utc']
    trigger = datetime.fromisoformat(trigger_utc or '')
    if trigger.tzinfo is None:
        raise ValueError('Specify trigger time with a UTC offset, for example 2026-06-29T15:06:58Z.')
    if not np.isfinite([trail_length, threshold]).all() or min(trail_length, threshold) <= 0:
        raise ValueError('Trail length and detection threshold must be finite and positive.')
    trigger = trigger.astimezone(timezone.utc)

    # Each input can be a FITS file or a directory of exposures.
    science_files = find_fits(science_dir)
    reference_files = find_fits(reference_dir)
    if not science_files:
        raise ValueError(f'No science FITS found at {science_dir}')
    calibration = load_calibration(calibration_paths) if calibration_paths else None
    output.mkdir(parents=True, exist_ok=False)
    if request:
        (output/'request.json').write_text(json.dumps(request, indent=2)+'\n')
        (output/'skymap.fits').write_bytes(skymap)

    images = []
    candidates = []
    for index, path in enumerate(science_files):
        row = dict(science=str(path.resolve()))
        images.append(row)

        # Read time, select references, then reproject and subtract.
        failed_step = 'invalid_science_header'
        try:
            header = fits.getheader(path)
            start, end = exposure_times(header)
            if not header.get('TELESCOP') or not header.get('FILTER'):
                raise ValueError('Science image needs TELESCOP and FILTER for reference selection.')
            row.update(start_utc=start.isoformat(), end_utc=end.isoformat())
            if end <= trigger:
                row['status'] = 'before_trigger'
                continue

            failed_step = 'invalid_science_wcs'
            rejected = []
            references = select_references(header, reference_files, trigger, rejected)
            row.update(references=[str(ref.resolve()) for ref in references], rejected_references=rejected)
            if not references:
                row['status'] = 'missing_previous_night_reference'
                print(f'{path.name}: no overlapping previous-night reference.', flush=True)
                continue

            failed_step = 'analysis_failed'
            science, reference, _, wcs, reference_variance = prepare_pair(path, references, calibration)
            products, peaks, diagnostics = analyze_pair(science, reference, wcs, trail_length, threshold)
        except (OSError, KeyError, TypeError, ValueError, NoConvergence, WcsError) as exc:
            row.update(status=failed_step, reason=str(exc))
            print(f'{path.name}: {exc}', flush=True)
            continue

        # Write this exposure's products, then add its rows to the batch catalog.
        folder = output/f'{index:04d}_{path.stem}'
        folder.mkdir()
        product_header = wcs.to_header(relax=True)
        product_header['BUNIT'] = 'ADU/s'
        variance_header = product_header.copy()
        variance_header['BUNIT'] = 'ADU2/s2'
        fits.HDUList([fits.PrimaryHDU(reference, product_header),
                      fits.ImageHDU(reference_variance, variance_header, name='VAR')]).writeto(
            folder/'reference_stack.fits')

        for name, image in products.items():
            product_header['BUNIT'] = '1' if name in ['snr', 'search_mask'] else 'ADU/s'
            fits.writeto(folder/f'{name}.fits', image, product_header)
        candidates.extend(dict(peak, science=row['science']) for peak in peaks)
        (folder/'diagnostics.json').write_text(json.dumps(diagnostics, indent=2)+'\n')
        plot_result(products, peaks, folder)
        row.update(status='analyzed', products=str(folder.resolve()), **diagnostics)
        print(f'{path.name}: {len(references)} reference images, {len(peaks)} residual candidates.', flush=True)
        del science, reference, reference_variance, products  # Release full-frame arrays before the next exposure.

    columns = ['sign', 'x', 'y', 'ra_deg', 'dec_deg', 'snr', 'difference_flux', 'science']
    with (output/'candidates.csv').open('w', newline='') as stream:
        catalog = csv.DictWriter(stream, columns, lineterminator='\n')
        catalog.writeheader()
        catalog.writerows(candidates)

    analyzed = sum(row['status'] == 'analyzed' for row in images)
    result = dict(event_id=request.get('event_id'), request_id=request.get('request_id'),
                  trigger_utc=trigger.isoformat(), images=images, analyzed_images=analyzed,
                  candidate_detections=len(candidates), scope='Residual candidates per exposure.')
    (output/'summary.json').write_text(json.dumps(result, indent=2)+'\n')
    print(f'Analyzed {analyzed}/{len(images)} science images. Results in {output}', flush=True)
    return result


def plot_result(products, candidates, output):
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    x = [row['x'] for row in candidates]
    y = [row['y'] for row in candidates]
    for ax, name in zip(axes, ['science_matched', 'reference_matched', 'difference']):
        image = products[name]
        height, width = image.shape
        step = (max(image.shape)+1023)//1024
        preview = image[::step, ::step]
        low, high = np.nanpercentile(preview, [5, 99.5])
        extent = (-step/2, (preview.shape[1]-.5)*step, -step/2, (preview.shape[0]-.5)*step)
        ax.imshow(preview, origin='lower', cmap='gray', vmin=low, vmax=high, extent=extent)
        ax.set(xlim=(-.5, width-.5), ylim=(-.5, height-.5), title=name)
        ax.plot(x, y, 'o', ms=8, mfc='none', mec='red')
    fig.tight_layout()
    fig.savefig(output/'comparison.png', dpi=120)
    plt.close(fig)


def wait_for_images(request_path, ready_file, output, trail_length=11.25, threshold=5, *, calibration_paths=None):
    request = json.loads(request_path.read_text())
    if request['status'] != 'ready':
        raise ValueError('The GW request is not active with a sky map.')
    request_id = request['request_id']
    summary = output/'summary.json'
    if summary.exists() and json.loads(summary.read_text())['request_id'] == request_id:
        print('This request was already analyzed; skipping.', flush=True)
        return

    print(f'Waiting for telescope completion signal: {ready_file}', flush=True)
    while True:
        current = json.loads(request_path.read_text())
        if current['status'] != 'ready' or current['request_id'] != request_id:
            raise ValueError('GW request was changed or withdrawn while waiting; select the current request.')
        if ready_file.exists():
            delivery = json.loads(ready_file.read_text())
            if delivery['event_id'] == request['event_id'] and delivery['request_id'] == request_id:
                break
        time.sleep(1)
    science_dir = ready_file.parent/delivery['science_dir']
    reference_dir = ready_file.parent/delivery['reference_dir']
    return analyze(request_path, science_dir, reference_dir, output, trail_length, threshold,
                   expected_request_id=request_id, calibration_paths=calibration_paths)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--science', type=Path, help='Local science FITS file or directory.')
    inputs.add_argument('--ready-file', type=Path, help='Delivery JSON written after the FITS are ready.')
    parser.add_argument('--reference', type=Path, help='Local reference FITS file or directory.')
    parser.add_argument('--trigger-utc', help='ISO trigger time with UTC offset for local analysis.')
    parser.add_argument('--request', type=Path, help='GW request JSON used with --ready-file.')
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--calibration', nargs=3, type=Path, metavar=('BIAS', 'DARK', 'FLAT'),
                        help='Master bias, dark and normalized flat for raw inputs.')
    parser.add_argument('--trail-length', type=float, default=11.25, help='Approximate vertical drift length in image pixels.')
    parser.add_argument('--threshold', type=float, default=5, help='Local empirical SNR threshold.')
    args = parser.parse_args()

    if args.science:
        if args.request or not (args.reference and args.trigger_utc):
            parser.error('Local analysis requires --science, --reference and --trigger-utc.')
        analyze(None, args.science, args.reference, args.output_dir, args.trail_length, args.threshold,
                trigger_utc=args.trigger_utc, calibration_paths=args.calibration)
    else:
        if not args.request or args.reference or args.trigger_utc:
            parser.error('GW delivery analysis requires --request and --ready-file.')
        wait_for_images(args.request, args.ready_file, args.output_dir, args.trail_length, args.threshold,
                        calibration_paths=args.calibration)
