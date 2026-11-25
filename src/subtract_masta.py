"""Core drift-image analysis: fit stars -> match PSFs -> subtract -> find residual peaks."""
import numpy as np
import sep
from scipy.ndimage import binary_opening, maximum_filter, minimum_filter, shift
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
    model = trail(xx, yy, *shape)
    design = np.column_stack([model.ravel(), np.ones(xx.size), xx.ravel(), yy.ravel()])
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


def find_stars(reference):
    """Select bright isolated standards from the reference, not science fluctuations."""
    data = np.ascontiguousarray(np.nan_to_num(reference), dtype=np.float64)
    objects = sep.extract(data, 5, err=mad(reference), mask=~np.isfinite(reference), minarea=8)
    ny, nx = reference.shape
    inside = ((objects['x'] > 70) & (objects['x'] < nx-70)
              & (objects['y'] > 110) & (objects['y'] < ny-110))
    stars = objects[inside]
    selected = []
    for star in stars[np.argsort(-stars['flux'])]:
        x, y = float(star['x']), float(star['y'])
        if np.count_nonzero(np.hypot(objects['x']-x, objects['y']-y) < 40) == 1:
            selected.append((x, y))
            if len(selected) == 20:
                break
    return selected, objects


def analyze_pair(science, reference, wcs, trail_length=11.25, threshold=5):
    """Analyze one already reprojected pair; return arrays, candidates and diagnostics."""
    # Fit the trail shapes on the same bright star in both exposures.
    stars, objects = find_stars(reference)
    if len(stars) < 3:
        raise ValueError('Need at least three isolated reference stars in the common image area.')
    # fit_star's length input follows the older twice-image-pixel convention.
    fit_length = 2*trail_length
    fit_bounds = [trail_length, 4*trail_length]
    x, y = stars[0]
    science_fit = fit_star(science, x, y, fit_length, fit_bounds)
    reference_fit = fit_star(reference, x, y, fit_length, fit_bounds)
    science_shape, reference_shape = science_fit['shape'], reference_fit['shape']

    # Use several isolated stars to estimate the residual alignment in (y, x).
    offsets = []
    for x, y in stars:
        try:
            s = fit_star(science, x, y, fit_length, fit_bounds, science_shape)
            r = fit_star(reference, x, y, fit_length, fit_bounds, reference_shape)
        except ValueError:
            continue
        if s['flux'] > 0 and r['flux'] > 0:
            offsets.append([s['y']-r['y'], s['x']-r['x']])

    if len(offsets) >= 3:
        offset = np.median(offsets, axis=0).tolist()
        alignment_method = 'median_star_shift'
    else:
        offset = [science_fit[key]-reference_fit[key] for key in ('y', 'x')]
        alignment_method = 'brightest_star_fallback'
    reference = shift(reference, offset, order=1, mode='constant', cval=np.nan)

    # Estimate the science-to-reference flux scale after alignment.
    ratios = []
    for x, y in stars:
        r = fit_star(reference, x, y, fit_length, fit_bounds, reference_shape)
        if r['flux'] > 0:
            science_flux = forced_flux(science, r['x'], r['y'], science_shape)
            ratios.append(science_flux/r['flux'])
    scale = float(np.median(ratios))
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError('Cannot determine a positive science/reference flux scale.')

    # Cross-convolve both exposures to the same PSF before subtraction.
    yy, xx = np.mgrid[-30:31, -12:13]
    psf_s = trail(xx, yy, *science_shape)
    psf_r = trail(xx, yy, *reference_shape)
    psf_s /= psf_s.sum()
    psf_r /= psf_r.sum()
    matched_s = fftconvolve(np.nan_to_num(science), psf_r, mode='same')
    matched_r = scale * fftconvolve(np.nan_to_num(reference), psf_s, mode='same')
    difference = matched_s - matched_r

    # Keep only pixels with full kernel support and mask long horizontal artifacts.
    common_psf = fftconvolve(psf_s, psf_r)
    kernel = common_psf - common_psf.mean(axis=0)[None, :] - common_psf.mean(axis=1)[:, None] + common_psf.mean()
    kernel /= np.sum(common_psf * kernel)
    valid = np.isfinite(science) & np.isfinite(reference)
    valid = minimum_filter(valid, size=kernel.shape, mode='constant', cval=0)
    horizontal = abs(science-np.nanmedian(science)) > 8*mad(science)
    horizontal = binary_opening(horizontal, structure=np.ones((1, 80)))
    valid &= ~maximum_filter(horizontal, size=(121, 25), mode='constant', cval=0)
    valid[:70] = valid[-70:] = False
    valid[:, :35] = valid[:, -35:] = False

    # Exclude stellar footprints when estimating the local background noise.
    blank = valid.copy()
    ny, nx = blank.shape
    for star in objects:
        x, y = star['x'], star['y']
        xs = slice(max(0, int(np.ceil(x-9))), min(nx, int(np.floor(x+9))+1))
        ys = slice(max(0, int(np.ceil(y-45))), min(ny, int(np.floor(y+45))+1))
        yy, xx = np.ogrid[ys, xs]
        blank[ys, xs] &= ((xx-x)/9)**2 + ((yy-y)/45)**2 > 1
    if blank.sum() < 1000:
        raise ValueError('Too few blank pixels to estimate local noise.')
    difference -= np.median(difference[blank])
    flux = fftconvolve(difference, kernel[::-1, ::-1], mode='same')
    flux -= np.median(flux[blank])
    noise = noise_grid(flux, blank)
    if not np.isfinite(noise).all() or np.any(noise <= 0):
        raise ValueError('Cannot estimate positive finite filter noise.')
    snr = flux/noise

    # Search for both positive and negative local extrema on the difference.
    candidates = []
    for sign in [1, -1]:
        signed_snr = sign*snr
        peaks = valid & (signed_snr >= threshold) & (signed_snr == maximum_filter(signed_snr, size=(43, 11)))
        ys, xs = np.where(peaks)
        sky = wcs.pixel_to_world(xs, ys).icrs
        for x, y, ra, dec in zip(xs, ys, sky.ra.deg, sky.dec.deg):
            candidates.append(dict(sign=sign, x=int(x), y=int(y), ra_deg=float(ra), dec_deg=float(dec),
                                   snr=float(snr[y, x]), difference_flux=float(flux[y, x])))
    candidates.sort(key=lambda row: -abs(row['snr']))

    products = dict(science_matched=matched_s, reference_matched=matched_r, difference=difference,
                    difference_flux=flux, snr=snr, search_mask=valid.astype(np.uint8))
    residuals = np.linalg.norm(np.asarray(offsets).reshape(-1, 2)-offset, axis=1)
    diagnostics = dict(scale=scale, scale_stars=len(ratios), scale_relative_scatter=float(mad(np.array(ratios))/scale),
                       reference_shift_yx=offset, science_psf=science_shape, reference_psf=reference_shape,
                       alignment_stars=len(offsets), alignment_stars_attempted=len(stars),
                       alignment_method=alignment_method,
                       alignment_median_residual_px=float(np.median(residuals)) if residuals.size else None,
                       alignment_p90_residual_px=float(np.percentile(residuals, 90)) if residuals.size else None,
                       searched_pixels=int(valid.sum()), candidates=len(candidates),
                       threshold_description=f'{threshold} times local empirical filter noise; not a global false-alarm probability')
    return products, candidates, diagnostics
