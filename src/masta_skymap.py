"""Read a GW probability map at native HEALPix resolution."""
import astropy.units as u
import astropy_healpix as hp
import numpy as np
from astropy.io import fits


def read_skymap(path):
    """Return non-overlapping NESTED cells, retaining the map's native resolution."""
    with fits.open(path) as hdus:
        tables = [h for h in hdus if h.header.get('PIXTYPE') == 'HEALPIX']
        if len(tables) != 1:
            raise ValueError('Require exactly one HEALPix probability table.')
        table = tables[0]
        header = table.header
        if header.get('COORDSYS') != 'C':
            raise ValueError('Require explicitly equatorial COORDSYS=C; no implicit rotation.')
        ordering = header.get('ORDERING')
        column = 'PROBDENSITY' if 'PROBDENSITY' in table.columns.names else 'PROB'
        values = np.asarray(table.data[column], dtype=float).ravel()

        # Convert every supported ordering to NESTED pixels at its own level.
        if ordering == 'NUNIQ':
            uniq = np.asarray(table.data['UNIQ']).ravel()
            if uniq.dtype.kind not in 'iu' or np.any(uniq < 4) or np.any(uniq >= 2**62):
                raise ValueError('Invalid integer UNIQ cells.')
            level, pixel = hp.uniq_to_level_ipix(uniq)
        elif ordering in ['RING', 'NESTED']:
            nside = header['NSIDE']
            if not isinstance(nside, int) or nside < 1 or nside & (nside-1):
                raise ValueError('NSIDE must be a positive power of two.')
            if header.get('INDXSCHM', 'IMPLICIT') != 'IMPLICIT':
                raise ValueError('Fixed-resolution maps currently require IMPLICIT indexing.')
            if len(values) != 12*nside*nside:
                raise ValueError('Probability length does not match NSIDE.')
            pixel = np.arange(12*nside*nside, dtype=np.int64)
            if ordering == 'RING':
                pixel = hp.HEALPix(nside=nside, order='ring').ring_to_nested(pixel)
            level = np.full(len(pixel), nside.bit_length()-1, dtype=np.int64)
        else:
            raise ValueError('Expected RING, NESTED or NUNIQ ordering.')

        if len(values) != len(pixel) or not len(values):
            raise ValueError('Probability length does not match the HEALPix cells.')
        unit = table.columns[column].unit
        if column == 'PROBDENSITY':
            if not unit:
                raise ValueError('PROBDENSITY requires an explicit inverse-solid-angle unit.')
            area = 4*np.pi / (12 * np.power(4., level))
            mass = (values*u.Unit(unit)).to_value(u.sr**-1) * area
        else:
            # LVK fixed maps often label probability per cell as pix-1.
            unit = u.Unit(unit) if unit else u.one
            probability_unit = u.pix**-1 if unit.is_equivalent(u.pix**-1) else u.one
            if not unit.is_equivalent(probability_unit):
                raise ValueError('PROB must be dimensionless or probability per pixel (pix-1).')
            mass = values * unit.to(probability_unit)
        metadata = {key: header.get(key) for key in
                    ['ORDERING', 'COORDSYS', 'OBJECT', 'DATE-OBS', 'MJD-OBS']}

    if np.any(~np.isfinite(mass)) or np.any(mass < 0) or not np.isclose(mass.sum(), 1, rtol=1e-5, atol=1e-8):
        raise ValueError('Probability must be finite, nonnegative and normalized; no silent renormalization.')
    # NESTED descendants form disjoint integer intervals at the finest level.
    width = np.int64(1) << (2*(level.max()-level))
    left = pixel*width
    order = np.argsort(left)
    left, width = left[order], width[order]
    if np.any(left[1:] < left[:-1]+width[:-1]):
        raise ValueError('Duplicate or overlapping HEALPix cells.')
    return dict(level=level[order], pixel=pixel[order], mass=mass[order],
                left=left, right=left+width, metadata=metadata)
