"""Core drift-image analysis: fit stars -> match PSFs -> subtract -> find residual peaks."""
import numpy as np
import sep
from scipy.ndimage import binary_dilation, binary_opening, maximum_filter, minimum_filter, shift
from scipy.signal import fftconvolve

from masta_psf import fit_star, trail


def mad(values):
    centre = np.nanmedian(values)
    return 1.4826 * np.nanmedian(abs(values - centre))


def forced_flux(image, x, y, shape):
    ix, iy = int(round(x)), int(round(y))
    yy, xx = np.mgrid[-30:31, -12:13]
    xx, yy = xx + ix - x, yy + iy - y
    pixels = image[iy-30:iy+31, ix-12:ix+13].ravel()
    design = np.array([trail(xx, yy, *shape).ravel(), np.ones(xx.size), xx.ravel(), yy.ravel()]).T
    finite = np.isfinite(pixels)
    coefficients = np.linalg.lstsq(design[finite], pixels[finite], rcond=None)[0]
    return float(coefficients[0])


def noise_grid(flux_map, blank):
    """Measure correlated filter noise from blank pixels in 100 x 100 cells."""
    ny, nx = flux_map.shape
    coarse = np.full(((ny + 99)//100, (nx + 99)//100), np.nan)
    for iy in range(coarse.shape[0]):
        for ix in range(coarse.shape[1]):
            patch = np.s_[iy*100:(iy+1)*100, ix*100:(ix+1)*100]
            values = flux_map[patch][blank[patch]]
            if len(values) > 300:
                coarse[iy, ix] = mad(values)
    coarse[~np.isfinite(coarse)] = np.nanmedian(coarse)
    return coarse.repeat(100, axis=0).repeat(100, axis=1)[:ny, :nx]


def subtract(science, reference, psf_science, psf_reference, scale):
    matched_science = fftconvolve(np.nan_to_num(science), psf_reference, mode='same')
    matched_reference = scale * fftconvolve(np.nan_to_num(reference), psf_science, mode='same')
    return matched_science, matched_reference, matched_science - matched_reference


def find_stars(reference):
    """Select bright isolated standards from the reference, not science fluctuations."""
    data = np.ascontiguousarray(np.nan_to_num(reference), dtype=np.float64)
    objects = sep.extract(data, 5, err=mad(reference), mask=~np.isfinite(reference), minarea=8)
    ny, nx = reference.shape
    inside = (objects['x'] > 70) & (objects['x'] < nx-70) & (objects['y'] > 110) & (objects['y'] < ny-110)
    stars = objects[inside]
    selected = []
    for star in stars[np.argsort(-stars['flux'])]:
        if np.sum(np.hypot(objects['x']-star['x'], objects['y']-star['y']) < 40) == 1:
            selected.append((float(star['x']), float(star['y'])))
    return selected[:20], objects


def analyze_pair(science, reference, wcs, trail_length=11.25, threshold=5):
    """Analyze one already reprojected pair; return arrays, candidates and diagnostics."""
    stars, objects = find_stars(reference)
    if len(stars) < 3:
        raise ValueError('Need at least three isolated reference stars in the common image area.')
    # fit_star uses the original RAW-length convention (twice these image pixels).
    x, y = stars[0]
    science_psf = fit_star(science, x, y, 2*trail_length, [trail_length, 4*trail_length])
    reference_psf = fit_star(reference, x, y, 2*trail_length, [trail_length, 4*trail_length])
    offset = [science_psf['y']-reference_psf['y'], science_psf['x']-reference_psf['x']]
    reference = shift(reference, offset, order=1, mode='constant', cval=np.nan)
    ratios = []
    for x, y in stars:
        r = fit_star(reference, x, y, 2*trail_length, [trail_length, 4*trail_length], reference_psf['shape'])
        if r['flux'] > 0:
            ratios.append(forced_flux(science, r['x'], r['y'], science_psf['shape']) / r['flux'])
    scale = float(np.median(ratios))
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError('Cannot determine a positive science/reference flux scale.')
    yy, xx = np.mgrid[-30:31, -12:13]
    psf_s = trail(xx, yy, *science_psf['shape'])
    psf_r = trail(xx, yy, *reference_psf['shape'])
    psf_s, psf_r = psf_s/psf_s.sum(), psf_r/psf_r.sum()
    common_psf = fftconvolve(psf_s, psf_r)
    kernel = common_psf - common_psf.mean(axis=0)[None, :] - common_psf.mean(axis=1)[:, None] + common_psf.mean()
    kernel /= np.sum(common_psf * kernel)
    matched_s, matched_r, difference = subtract(science, reference, psf_s, psf_r, scale)
    valid = minimum_filter((np.isfinite(science) & np.isfinite(reference)).astype(np.uint8),
                           size=(121, 49), mode='constant', cval=0).astype(bool)
    horizontal = binary_opening(abs(science-np.nanmedian(science)) > 8*mad(science), structure=np.ones((1, 80)))
    valid &= ~binary_dilation(horizontal, structure=np.ones((121, 25)))
    valid[:70] = valid[-70:] = False
    valid[:, :35] = valid[:, -35:] = False
    yy, xx = np.indices(science.shape)
    blank = valid.copy()
    for star in objects:
        blank &= ((xx-star['x'])/9)**2 + ((yy-star['y'])/45)**2 > 1
    if blank.sum() < 1000:
        raise ValueError('Too few blank pixels to estimate local noise.')
    difference -= np.median(difference[blank])
    flux = fftconvolve(difference, kernel[::-1, ::-1], mode='same')
    flux -= np.median(flux[blank])
    noise = noise_grid(flux, blank)
    if not np.isfinite(noise).all() or np.any(noise <= 0):
        raise ValueError('Cannot estimate positive finite filter noise.')
    snr = flux/noise
    candidates = []
    for sign in [1, -1]:
        peaks = valid & (sign*snr >= threshold) & (sign*snr == maximum_filter(sign*snr, size=(43, 11)))
        for y, x in zip(*np.where(peaks)):
            ra, dec = wcs.pixel_to_world_values(x, y)
            candidates.append(dict(sign=sign, x=int(x), y=int(y), ra_deg=float(ra), dec_deg=float(dec),
                                   snr=float(snr[y, x]), difference_flux=float(flux[y, x])))
    candidates.sort(key=lambda row: -abs(row['snr']))
    products = dict(science_matched=matched_s, reference_matched=matched_r, difference=difference,
                    difference_flux=flux, snr=snr, search_mask=valid.astype(np.uint8))
    diagnostics = dict(scale=scale, scale_stars=len(ratios), scale_relative_scatter=float(mad(np.array(ratios))/scale),
                       reference_shift_yx=offset, science_psf=science_psf['shape'], reference_psf=reference_psf['shape'],
                       searched_pixels=int(valid.sum()), candidates=len(candidates),
                       threshold_description=f'{threshold} times local empirical filter noise; not a global false-alarm probability')
    return products, candidates, diagnostics
