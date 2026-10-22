"""Simulate a delayed telescope delivery, including a known optical transient."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import time

import numpy as np
import astropy_healpix as hp
from astropy.io import fits
from astropy.wcs import WCS

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'scripts'))
from masta_psf import trail
from masta_skymap import read_skymap


def simulate(request_path, ready_file, delay=3):
    request = json.loads(request_path.read_text())
    print(f'SIMULATION: waiting {delay} seconds for night/exposures.', flush=True)
    time.sleep(delay)
    root = ready_file.parent
    science_dir, reference_dir = root/'science', root/'reference'
    science_dir.mkdir(parents=True, exist_ok=True)
    reference_dir.mkdir(parents=True, exist_ok=True)
    wcs = WCS(naxis=2)
    wcs.wcs.ctype = ['RA---TAN', 'DEC--TAN']
    sky = read_skymap(request_path.parent/request['skymap_file'])
    # Choose the peak probability density for this small simulated field.
    density = sky['mass'] * np.power(4., sky['level'])
    peak = int(np.argmax(density))
    ra, dec = hp.HEALPix(nside=2**int(sky['level'][peak]), order='nested').healpix_to_lonlat(sky['pixel'][peak])
    wcs.wcs.crval = [ra.deg, dec.deg]
    wcs.wcs.crpix = [256.5, 256.5]
    wcs.wcs.cdelt = [-5/3600, 5/3600]
    yy, xx = np.mgrid[:512, :512]
    rng = np.random.default_rng(20261021)
    stars = [(110, 140, 90000), (250, 150, 70000), (390, 140, 60000),
             (120, 280, 50000), (390, 280, 40000), (250, 380, 35000)]
    trigger = datetime.fromisoformat(request['trigger_utc'])
    transient_x, transient_y, transient_flux = 280, 265, 15000
    for kind, folder in [('reference', reference_dir), ('science', science_dir)]:
        for frame in range(2):
            image = 100 + .02*xx + .03*yy + rng.normal(0, 2, xx.shape)
            shape = (1.0, 1.1, 11.5, .01) if kind == 'reference' else (1.3, 1.4, 12, .01)
            scale = 1 if kind == 'reference' else 1.2
            for x, y, flux in stars:
                image += scale*flux*trail(xx-x, yy-y, *shape)
            if kind == 'science':
                image += transient_flux*trail(xx-transient_x, yy-transient_y, *shape)
            header = wcs.to_header()
            taken = trigger + timedelta(days=-1 if kind == 'reference' else 0, seconds=20+frame*6)
            header['DATE-OBS'] = taken.astimezone(timezone.utc).isoformat().replace('+00:00', '')
            header['TIMESYS'] = 'UTC'
            header['EXPTIME'] = 5
            header['TELESCOP'] = 'MASTA-SIMULATOR'
            header['FILTER'] = 'white'
            header['BUNIT'] = 'ADU'
            header['SIMULATE'] = True
            fits.writeto(folder/f'{kind}_{frame}.fits', image.astype(np.float32), header, overwrite=True)
    ra, dec = wcs.pixel_to_world_values(transient_x, transient_y)
    truth = dict(simulated=True, field_center_deg=wcs.wcs.crval.tolist(), transient_x=transient_x, transient_y=transient_y,
                 ra_deg=float(ra), dec_deg=float(dec), difference_flux_adu_per_second=transient_flux/5)
    (root/'truth.json').write_text(json.dumps(truth, indent=2)+'\n')
    delivery = dict(schema='masta-delivery-v1', simulated=True, event_id=request['event_id'],
                    request_id=request['request_id'], science_dir='science', reference_dir='reference')
    # Publish the completion signal only after every FITS file has been closed.
    temporary = ready_file.with_suffix('.tmp')
    temporary.write_text(json.dumps(delivery, indent=2)+'\n')
    temporary.replace(ready_file)
    print(f'SIMULATION: images finished -> {ready_file}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', required=True, type=Path)
    parser.add_argument('--ready-file', required=True, type=Path)
    parser.add_argument('--delay-seconds', type=float, default=3)
    args = parser.parse_args()
    simulate(args.request, args.ready_file, args.delay_seconds)
