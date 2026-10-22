"""Find local FITS images and align a previous-night reference onto a science image."""
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import sep
from astropy.io import fits
from astropy.time import Time
from astropy.wcs import WCS
from scipy.ndimage import map_coordinates


def find_fits(directory):
    return sorted(path for path in Path(directory).rglob('*')
                  if path.is_file() and path.suffix.lower() in ['.fits', '.fit', '.fts'])


def exposure_times(header):
    if header.get('TIMESYS', 'UTC') != 'UTC':
        raise ValueError('Input exposure times must use UTC.')
    start = Time(header['DATE-OBS'], scale='utc').to_datetime(timezone=timezone.utc)
    end = (Time(header['DATE-END'], scale='utc').to_datetime(timezone=timezone.utc)
           if 'DATE-END' in header else start + timedelta(seconds=float(header['EXPTIME'])))
    return start, end


def previous_night(header):
    """A Lenghu observing night runs from local noon to the next local noon."""
    local = exposure_times(header)[0].astimezone(ZoneInfo('Asia/Shanghai'))
    night_date = (local-timedelta(hours=12)).date()
    end = datetime.combine(night_date, time(12), tzinfo=ZoneInfo('Asia/Shanghai'))
    return end-timedelta(days=1), end


def select_references(science_header, reference_files, trigger):
    start, end = previous_night(science_header)
    science_wcs = WCS(science_header).celestial
    selected = []
    for path in reference_files:
        header = fits.getheader(path)
        taken, finished = exposure_times(header)
        if not (start <= taken < end and finished <= trigger):
            continue
        if (header['TELESCOP'], header['FILTER']) != (science_header['TELESCOP'], science_header['FILTER']):
            continue
        reference_wcs = WCS(header).celestial
        if not reference_wcs.has_celestial:
            raise ValueError(f'Missing celestial WCS: {path}')
        # WCS footprint overlap, not similarity of filenames or pointing labels.
        corners = reference_wcs.calc_footprint(axes=(header['NAXIS1'], header['NAXIS2']))
        x, y = science_wcs.world_to_pixel_values(corners[:, 0], corners[:, 1])
        if x.max() >= 0 and x.min() < science_header['NAXIS1'] and y.max() >= 0 and y.min() < science_header['NAXIS2']:
            selected.append(path)
    return selected


def read_image(path):
    data, header = fits.getdata(path, header=True)
    image = np.ascontiguousarray(data, dtype=np.float64)
    wcs = WCS(header).celestial
    if image.ndim != 2 or not wcs.has_celestial:
        raise ValueError(f'Need a 2D image with celestial WCS: {path}')
    valid = np.isfinite(image) & (image < float(header.get('SATURATE', 65000)))
    image[~valid] = np.nanmedian(image[valid])
    image -= sep.Background(image, mask=~valid, bw=64, bh=64).back()
    exposure = float(header['EXPTIME'])
    if exposure <= 0:
        raise ValueError('EXPTIME must be positive.')
    image /= exposure
    image[~valid] = np.nan
    return image, header, wcs


def prepare_pair(science_path, reference_paths):
    science, header, wcs = read_image(science_path)
    yy, xx = np.indices(science.shape)
    ra, dec = wcs.pixel_to_world_values(xx, yy)
    total = np.zeros_like(science)
    count = np.zeros_like(science)
    for path in reference_paths:
        reference, reference_header, reference_wcs = read_image(path)
        x, y = reference_wcs.world_to_pixel_values(ra, dec)
        valid = np.isfinite(reference)
        sampled = map_coordinates(np.nan_to_num(reference), [y, x], order=1, mode='constant', cval=0)
        weight = map_coordinates(valid.astype(float), [y, x], order=1, mode='constant', cval=0)
        covered = weight > .999
        # Convert flux per reference pixel to flux per science pixel.
        area_ratio = abs(np.linalg.det(wcs.pixel_scale_matrix)/np.linalg.det(reference_wcs.pixel_scale_matrix))
        total += sampled * area_ratio * covered
        count += covered
    reference = np.divide(total, count, out=np.full_like(total, np.nan), where=count > 0)
    science[count == 0] = np.nan
    return science, reference, header, wcs
