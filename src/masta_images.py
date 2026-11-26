"""Find local FITS images and align a previous-night reference onto a science image."""
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import sep
from astropy.io import fits
from astropy.time import Time
from astropy.wcs import WCS
from astropy.wcs.utils import skycoord_to_pixel
from astropy.wcs.wcs import NoConvergence, WcsError
from scipy.ndimage import binary_dilation, map_coordinates


def find_fits(path):
    path = Path(path)
    files = [path] if path.is_file() else path.rglob('*')
    return sorted(file for file in files if file.is_file() and file.suffix.lower() in {'.fits', '.fit', '.fts'})


def exposure_times(header):
    if header.get('TIMESYS', 'UTC') != 'UTC':
        raise ValueError('Input exposure times must use UTC.')
    start = Time(header['DATE-OBS'], scale='utc').to_datetime(timezone=timezone.utc)
    exposure = float(header['EXPTIME'])
    if not np.isfinite(exposure) or exposure <= 0:
        raise ValueError('EXPTIME must be finite and positive.')
    if 'DATE-END' in header:
        end = Time(header['DATE-END'], scale='utc').to_datetime(timezone=timezone.utc)
    else:
        end = start + timedelta(seconds=exposure)
    if end <= start:
        raise ValueError('Exposure must end after it starts.')
    return start, end


def checked_wcs(header):
    """Check internal geometry; absolute accuracy requires a star-catalog match."""
    nx, ny = header.get('NAXIS1', 0), header.get('NAXIS2', 0)
    if header.get('NAXIS') != 2 or min(nx, ny) < 2:
        raise ValueError('Need a two-dimensional FITS image.')
    try:
        wcs = WCS(header).celestial
        if not wcs.has_celestial:
            raise ValueError('No celestial WCS. Nominal pointing is insufficient.')
        xx, yy = np.meshgrid(np.linspace(0, nx-1, 5), np.linspace(0, ny-1, 5))
        sky = wcs.pixel_to_world(xx, yy)
        x, y = skycoord_to_pixel(sky, wcs, origin=0)
    except (WcsError, NoConvergence) as exc:
        raise ValueError(f'Invalid celestial WCS: {exc}') from exc
    error = np.hypot(x-xx, y-yy)
    if not np.all(np.isfinite(error)) or error.max() > .05:
        raise ValueError('Celestial WCS does not round trip within 0.05 pixels on the check grid.')
    return wcs


def previous_night(header):
    """A Lenghu observing night runs from local noon to the next local noon."""
    local = exposure_times(header)[0].astimezone(ZoneInfo('Asia/Shanghai'))
    night_date = (local-timedelta(hours=12)).date()
    end = datetime.combine(night_date, time(12), tzinfo=ZoneInfo('Asia/Shanghai'))
    return end-timedelta(days=1), end


def select_references(science_header, reference_files, trigger, rejected=None):
    night_start, night_end = previous_night(science_header)
    science_wcs = checked_wcs(science_header)
    detector_filter = science_header['TELESCOP'], science_header['FILTER']
    width, height = science_header['NAXIS1'], science_header['NAXIS2']

    selected = []
    for path in reference_files:
        try:
            header = fits.getheader(path)
            start, end = exposure_times(header)
            if not (night_start <= start < night_end and end <= trigger):
                continue
            if (header['TELESCOP'], header['FILTER']) != detector_filter:
                continue
            if any(key in header and key in science_header and header[key] != science_header[key]
                   for key in ('SN', 'SSORMODE', 'BAND')):
                continue

            reference_wcs = checked_wcs(header)
            # This is a coarse overlap check. Reprojection supplies the pixel mask.
            rx, ry = header['NAXIS1']-1, header['NAXIS2']-1
            corners = reference_wcs.pixel_to_world([0, rx, rx, 0], [0, 0, ry, ry])
            x, y = science_wcs.world_to_pixel(corners)
            if x.max() >= 0 and x.min() < width and y.max() >= 0 and y.min() < height:
                selected.append(path)
        except (OSError, KeyError, TypeError, ValueError, WcsError, NoConvergence) as exc:
            if rejected is not None:
                rejected.append(dict(path=str(path.resolve()), reason=str(exc)))
    return selected


def load_calibration(paths):
    bias_path, dark_path, flat_path = paths
    bias, bias_header = fits.getdata(bias_path, header=True)
    dark, dark_header = fits.getdata(dark_path, header=True)
    flat, flat_header = fits.getdata(flat_path, header=True)
    dark_exposure = float(dark_header['EXPTIME'])
    if not np.isfinite(dark_exposure) or dark_exposure <= 0:
        raise ValueError('Master dark must have a positive EXPTIME.')
    return (bias.astype(np.float32), dark.astype(np.float32) / dark_exposure,
            flat.astype(np.float32), (bias_header, dark_header, flat_header))


def read_image(path, calibration=None):
    data, header = fits.getdata(path, header=True)
    wcs = checked_wcs(header)
    exposure = float(header['EXPTIME'])
    if not np.isfinite(exposure) or exposure <= 0:
        raise ValueError('EXPTIME must be finite and positive.')

    image = np.array(data, dtype=np.float32, order='C')
    bad = ~np.isfinite(image) | (image >= float(header.get('SATURATE', 65000)))
    if calibration is not None:
        bias, dark_rate, flat, master_headers = calibration
        if any(frame.shape != image.shape for frame in (bias, dark_rate, flat)):
            raise ValueError(f'Calibration dimensions do not match {path}.')
        for master in master_headers:
            if any(key in header and key in master and header[key] != master[key]
                   for key in ('SN', 'SSORMODE')):
                raise ValueError(f'Calibration camera or readout mode does not match {path}.')
        if 'BAND' in header and header['BAND'] != master_headers[2].get('BAND', header['BAND']):
            raise ValueError(f'Flat band does not match {path}.')

        bad |= ~np.isfinite(flat) | (flat <= 0)
        image -= bias + exposure * dark_rate
        np.divide(image, flat, out=image, where=~bad)
        bad |= ~np.isfinite(image)

    if bad.all():
        raise ValueError(f'No usable pixels: {path}')
    image[bad] = 0

    # Mask sources when fitting the sky. Keep their pixels in the science image.
    rough_sky = sep.Background(image, mask=bad, bw=128, bh=128)
    _, segments = sep.extract(image - rough_sky.back(), 1.5, err=rough_sky.globalrms,
                              mask=bad, minarea=5, segmentation_map=True)
    sky_mask = bad | binary_dilation(segments > 0, iterations=2)
    sky = sep.Background(image, mask=sky_mask, bw=128, bh=128)
    image -= sky.back()
    image /= exposure
    image[bad] = np.nan
    return image, header, wcs, (sky.globalrms / exposure) ** 2


def prepare_pair(science_path, reference_paths, calibration=None):
    science, header, wcs, _ = read_image(science_path, calibration)
    reference_sum = np.zeros_like(science)
    weight_sum = np.zeros_like(science)
    ny, nx = science.shape
    science_area = abs(np.linalg.det(wcs.pixel_scale_matrix))

    for path in reference_paths:
        reference, _, reference_wcs, sky_variance = read_image(path, calibration)
        valid = np.isfinite(reference).astype(np.float32)
        np.nan_to_num(reference, copy=False)
        area_ratio = science_area / abs(np.linalg.det(reference_wcs.pixel_scale_matrix))
        if not np.isfinite(sky_variance) or sky_variance <= 0:
            raise ValueError(f'No positive sky variance in {path}.')
        inverse_variance = 1 / (sky_variance * area_ratio**2)

        # Reproject a strip at a time to bound the WCS work arrays on full frames.
        for start in range(0, ny, 256):
            rows = slice(start, min(start+256, ny))
            yy, xx = np.mgrid[rows, :nx]
            sky = wcs.pixel_to_world(xx, yy)
            try:
                ref_x, ref_y = skycoord_to_pixel(sky, reference_wcs, origin=0)
            except NoConvergence as exc:
                pixels = exc.best_solution.copy()
                for indices in [exc.divergent, exc.slow_conv]:
                    if indices is not None:
                        pixels[indices] = -1
                ref_x, ref_y = pixels.T.reshape(2, *xx.shape)
            sampled = map_coordinates(reference, [ref_y, ref_x], order=1)
            covered = map_coordinates(valid, [ref_y, ref_x], order=1) > .999
            weights = inverse_variance * covered
            reference_sum[rows] += sampled * area_ratio * weights
            weight_sum[rows] += weights

    covered = weight_sum > 0
    np.divide(reference_sum, weight_sum, out=reference_sum, where=covered)
    variance = np.divide(1, weight_sum, out=np.full_like(weight_sum, np.nan), where=covered)
    reference_sum[~covered] = science[~covered] = np.nan
    return science, reference_sum, header, wcs, variance
