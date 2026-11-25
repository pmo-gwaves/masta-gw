"""One-command offline demonstration: mock GW -> wait -> mock FITS -> transient search."""
import argparse
import base64
import io
import json
from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor

import astropy.units as u
from astropy.io import fits
from astropy_healpix import HEALPix
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'src'))
from watch_masta_gw import parse_notice_bytes
from analyze_masta import wait_for_images
from simulate_telescope import simulate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--delay-seconds', type=float, default=3)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    probability = np.zeros(12*32*32)
    pixel = HEALPix(nside=32, order='nested').lonlat_to_healpix(120*u.deg, 30*u.deg)
    probability[pixel] = 1
    table = fits.BinTableHDU.from_columns([fits.Column(name='PROB', format='D', array=probability)])
    table.header.update(PIXTYPE='HEALPIX', ORDERING='NESTED', NSIDE=32, COORDSYS='C',
                        **{'DATE-OBS': '2026-06-29T15:06:58'})
    buffer = io.BytesIO()
    table.writeto(buffer)
    notice = dict(superevent_id='MS260629a', alert_type='PRELIMINARY', time_created='2026-06-29T15:10:00Z',
                  event=dict(time='2026-06-29T15:06:58Z', search='MDC',
                             skymap=base64.b64encode(buffer.getvalue()).decode()))
    request = parse_notice_bytes(json.dumps(notice).encode(), args.output_dir/'gw', allow_mock=True)
    ready = args.output_dir/'delivery/ready.json'
    # Only the demo emulates a telescope. The analysis reads the same ready.json contract.
    with ThreadPoolExecutor(max_workers=1) as pool:
        telescope = pool.submit(simulate, request, ready, args.delay_seconds)
        wait_for_images(request, ready, args.output_dir/'analysis')
        telescope.result()
    print(f'SIMULATION complete. Injected source truth: {ready.parent}/truth.json')


if __name__ == '__main__':
    main()
