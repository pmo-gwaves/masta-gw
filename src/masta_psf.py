"""Shared pixel-integrated trail PSF, in the pixel units supplied by the caller."""
import numpy as np
from scipy.special import erf
from scipy.optimize import least_squares


def trail(x, y, sx, sy, length, angle):
    """Pixel-integrated Gaussian blurred by a constant-velocity vertical trail."""
    image = np.zeros_like(x, dtype=float)
    cosine, sine = np.cos(angle), np.sin(angle)
    for dx in [-1 / 3, 0, 1 / 3]:
        for dy in [-1 / 3, 0, 1 / 3]:
            across = (x + dx)*cosine - (y + dy)*sine
            along = (x + dx)*sine + (y + dy)*cosine
            longitudinal = (erf((along + length / 2) / (2**.5 * sy)) -
                            erf((along - length / 2) / (2**.5 * sy))) / (2 * length)
            transverse = np.exp(-.5 * (across / sx)**2) / ((2 * np.pi)**.5 * sx)
            image += transverse * longitudinal / 9
    return image


def fit_star(image, x, y, initial_length, length_range, shape=None):
    """Fit flux, centroid and a sky plane on a fixed integer-pixel coordinate grid."""
    ix, iy = int(round(x)), int(round(y))
    cutout = image[iy-30:iy+31, ix-12:ix+13]
    if cutout.shape != (61, 25) or not np.isfinite(cutout).all():
        raise ValueError('PSF fit requires a complete finite stellar cutout.')
    yy, xx = np.mgrid[-30:31, -12:13]
    edge = cutout[:, :5]
    noise = 1.4826*np.median(abs(edge-np.median(edge)))
    if not np.isfinite(noise) or noise <= 0:
        raise ValueError('PSF fit requires positive finite background noise.')
    background = np.median(cutout)
    initial_flux = max(1, float(np.sum(cutout-background)))
    initial = [initial_flux, 0, 0, background, 0, 0]
    lower, upper = [-1e8, -4, -5, -1e5, -1e3, -1e3], [1e8, 4, 5, 1e5, 1e3, 1e3]
    if shape is None:
        initial += [1, 1, initial_length/2, 0]
        lower += [.3, .3, length_range[0]/2, -.06]
        upper += [3, 5, length_range[1]/2, .06]

    def residual(p):
        psf_shape = p[6:] if shape is None else shape
        model = p[0]*trail(xx-p[1], yy-p[2], *psf_shape)
        return ((model+p[3]+p[4]*xx+p[5]*yy-cutout)/noise).ravel()

    # Flux and subpixel position have very different scales; scale each Jacobian column.
    # A blended trail can have nearby local minima. Compare fixed starts at the same objective.
    trials = []
    for offset in ([-.5, 0, .5] if shape is None else [0]):
        seed = np.array(initial, dtype=float)
        seed[2] += offset
        result = least_squares(residual, seed, bounds=(lower, upper), loss='soft_l1', x_scale='jac',
                               max_nfev=1000, ftol=1e-11, xtol=1e-11, gtol=1e-8)
        trials.append(result)
    converged = [result for result in trials if result.success and np.isfinite(result.x).all()]
    if not converged:
        raise ValueError('PSF fit did not converge: '+trials[0].message)
    fit = min(converged, key=lambda result: result.cost)
    p = fit.x
    covariance = np.linalg.pinv(fit.jac.T@fit.jac)
    return dict(flux=float(p[0]), error=float(np.sqrt(covariance[0, 0])),
                x=float(ix+p[1]), y=float(iy+p[2]), shape=list(p[6:] if shape is None else shape),
                noise=float(noise), residual_rms=float(np.std(residual(p))),
                optimizer=dict(success=True, nfev=fit.nfev, cost=float(fit.cost), optimality=float(fit.optimality),
                               starts=len(trials), converged_starts=len(converged)))

