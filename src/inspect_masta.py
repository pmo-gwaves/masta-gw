"""Inspect local MASTA FITS headers and sampled pixels before image analysis."""
import argparse
import json
from pathlib import Path

import numpy as np
import sep
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.wcs.utils import skycoord_to_pixel
from astropy.wcs.wcs import NoConvergence

from masta_images import checked_wcs, exposure_times


def sample_pixels(hdu):
    """Measure sky and stellar shape in nine cutouts, in native image pixels."""
    ny, nx = hdu.shape
    height, width = min(ny, 512), min(nx, 512)
    ys = np.linspace(0, ny-height, min(ny//height, 3), dtype=int)
    xs = np.linspace(0, nx-width, min(nx//width, 3), dtype=int)
    saturation = hdu.header.get('SATURATE')
    saturation = float(saturation) if saturation is not None else None
    patches = []
    for y in ys:
        for x in xs:
            pixels = np.ascontiguousarray(hdu.section[y:y+height, x:x+width], dtype=np.float32)
            finite = np.isfinite(pixels)
            mask = ~finite
            row = dict(x=int(x), y=int(y), valid_pixels=int(finite.sum()), pixel_count=pixels.size,
                       saturated_pixels=None)
            if saturation is not None:
                saturated = finite & (pixels >= saturation)
                mask |= saturated
                row['saturated_pixels'] = int(saturated.sum())
            patches.append(row)
            if not np.any(~mask):
                continue
            pixels[mask] = np.median(pixels[~mask])
            sky = sep.Background(pixels, mask=mask, bw=64, bh=64)
            row.update(background_adu=float(sky.globalback), background_rms_adu=float(sky.globalrms))
            if not np.isfinite(sky.globalrms) or sky.globalrms <= 0:
                continue
            objects = sep.extract(pixels - sky.back(), 5, err=sky.globalrms, minarea=8, mask=mask)
            row['sep_detections'] = len(objects)
            good = ((objects['flag'] == 0) & (objects['a'] > 0) & (objects['b'] > 0)
                    & (objects['x'] > 20) & (objects['x'] < width-20)
                    & (objects['y'] > 20) & (objects['y'] < height-20))
            stars = objects[good]
            row['shape_detections'] = len(stars)
            if len(stars):
                row.update(median_major_axis_px=float(np.median(stars['a'])),
                           median_minor_axis_px=float(np.median(stars['b'])),
                           median_elongation=float(np.median(stars['a']/stars['b'])))
    return dict(cutout_shape_yx=[height, width], saturation_threshold_adu=saturation,
                sep_detections=sum(p.get('sep_detections', 0) for p in patches),
                shape_detections=sum(p.get('shape_detections', 0) for p in patches), patches=patches)


def inspect_image(path, target=None, pixels=True):
    row = dict(path=str(path.resolve()), time_status='unknown', wcs_status='unknown')
    if target is not None:
        row['target_coverage'] = 'unknown'

    # Read the header and only the sampled pixel regions needed for quality checks.
    try:
        with fits.open(path, memmap=False) as hdus:
            hdu = hdus[0]
            header = hdu.header
            shape = hdu.shape
            if pixels and len(shape) == 2 and min(shape) > 0:
                try:
                    row['pixel_sample'] = sample_pixels(hdu)
                except (OSError, ValueError, TypeError) as exc:
                    row['inspection_error'] = str(exc)
    except (OSError, ValueError, TypeError) as exc:
        row['inspection_error'] = str(exc)
        return row

    # Report the exposure and nominal pointing as stored in the header.
    ra, dec = header.get('RA'), header.get('DEC')
    frame = header.get('RADECSYS', header.get('RADESYS'))
    row.update(shape_yx=list(shape), detector=header.get('TELESCOP'), serial=header.get('SN'),
               filter=header.get('FILTER'), track=header.get('TRACK'),
               nominal_ra=ra, nominal_dec=dec, nominal_frame=frame)
    try:
        start, end = exposure_times(header)
        row.update(time_status='read_from_fits', start_utc=start.isoformat(), end_utc=end.isoformat(),
                   exposure_seconds=float(header['EXPTIME']))
    except (ValueError, TypeError, KeyError) as exc:
        row['time_reason'] = str(exc)

    # Only the WCS supplies the image's sky footprint.
    try:
        wcs = checked_wcs(header)
    except ValueError as exc:
        row['wcs_reason'] = str(exc)
        return row

    ny, nx = shape
    center = wcs.pixel_to_world((nx-1)/2, (ny-1)/2).icrs
    row.update(wcs_status='geometry_ok', wcs_center_icrs_deg=[center.ra.deg, center.dec.deg])
    if (frame == 'ICRS' and isinstance(ra, (int, float)) and isinstance(dec, (int, float))
            and 0 <= ra < 360 and -90 <= dec <= 90):
        nominal = SkyCoord(ra, dec, unit='deg')
        row['nominal_offset_deg_assuming_degrees'] = center.separation(nominal).deg

    if target is None:
        return row
    try:
        x, y = map(float, skycoord_to_pixel(target, wcs, origin=0))
    except NoConvergence:
        x = y = np.nan
        row['target_reason'] = 'SIP inverse did not converge.'

    if np.isfinite([x, y]).all():
        inside = -.5 <= x < nx-.5 and -.5 <= y < ny-.5
        row['target_coverage'] = 'inside' if inside else 'outside'
        if inside:
            row['target_pixel_xy_zero_based'] = [x, y]
    else:
        # Test far-off targets against the forward footprint when SIP inversion fails.
        xx, yy = np.meshgrid(np.linspace(-.5, nx-.5, 9), np.linspace(-.5, ny-.5, 9))
        radius = center.separation(wcs.pixel_to_world(xx, yy)).deg.max()
        if np.isfinite(radius) and center.separation(target).deg > 2*radius:
            row.update(target_coverage='outside',
                       target_reason='Far outside the footprint sampled by the forward WCS.')
    return row


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', nargs='+', type=Path)
    parser.add_argument('--target', nargs=2, type=float, metavar=('RA_DEG', 'DEC_DEG'), help='ICRS point position.')
    parser.add_argument('--headers-only', action='store_true')
    parser.add_argument('--output-dir', required=True, type=Path)
    args = parser.parse_args()

    target = SkyCoord(*args.target, unit='deg') if args.target else None
    rows = []
    for path in args.images:
        row = inspect_image(path, target, pixels=not args.headers_only)
        rows.append(row)
        print(path.name, row['wcs_status'], row.get('target_coverage', ''), flush=True)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    report = dict(wcs_check='Internal FITS WCS geometry only; absolute accuracy requires catalog matching.',
                  pixel_sample='Native-pixel cutouts; uncalibrated ADU and SEP shape diagnostics.',
                  target_icrs_deg=[target.ra.deg, target.dec.deg] if target is not None else None,
                  images=rows)
    output = args.output_dir / 'frame_quality.json'
    output.write_text(json.dumps(report, indent=2)+'\n')
    print(f'Report: {output}', flush=True)
