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
from scipy.ndimage import map_coordinates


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


def read_image(path):
    data, header = fits.getdata(path, header=True)
    wcs = checked_wcs(header)
    exposure = float(header['EXPTIME'])
    if not np.isfinite(exposure) or exposure <= 0:
        raise ValueError('EXPTIME must be finite and positive.')

    image = np.ascontiguousarray(data, dtype=np.float64)
    valid = np.isfinite(image) & (image < float(header.get('SATURATE', 65000)))
    if not np.any(valid):
        raise ValueError(f'No usable pixels: {path}')
    if not np.all(valid):
        image[~valid] = np.nanmedian(image[valid])
    image -= sep.Background(image, mask=~valid, bw=64, bh=64).back()
    image /= exposure
    image[~valid] = np.nan
    return image, header, wcs


def prepare_pair(science_path, reference_paths):
    science, header, wcs = read_image(science_path)
    reference_sum = np.zeros_like(science)
    count = np.zeros(science.shape, dtype=np.int32)
    ny, nx = science.shape
    science_area = abs(np.linalg.det(wcs.pixel_scale_matrix))

    for path in reference_paths:
        reference, _, reference_wcs = read_image(path)
        valid = np.isfinite(reference).astype(np.float32)
        np.nan_to_num(reference, copy=False)
        area_ratio = science_area / abs(np.linalg.det(reference_wcs.pixel_scale_matrix))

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
            weight = map_coordinates(valid, [ref_y, ref_x], order=1)
            covered = weight > .999
            reference_sum[rows] += sampled * area_ratio * covered
            count[rows] += covered

    covered = count > 0
    np.divide(reference_sum, count, out=reference_sum, where=covered)
    reference_sum[~covered] = science[~covered] = np.nan
    return science, reference_sum, header, wcs
