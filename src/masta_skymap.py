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


def save_skymap_png(skymap_path, png_path, event_id):
    """Project HEALPix probability density onto an all-sky Mollweide map."""
    from matplotlib.colors import LogNorm
    from matplotlib.figure import Figure

    sky = read_skymap(skymap_path)
    level = sky['level']
    area = 4*np.pi / (12 * 4.**level)
    density = sky['mass'] / area

    # Sample the native cells on a grid with RA increasing to the left.
    lon_edges = np.linspace(-np.pi, np.pi, 1201)
    dec_edges = np.linspace(-np.pi/2, np.pi/2, 601)
    lon = (lon_edges[:-1]+lon_edges[1:])/2
    dec = (dec_edges[:-1]+dec_edges[1:])/2
    grid = hp.HEALPix(nside=2**int(level.max()), order='nested')
    pixel = grid.lonlat_to_healpix((np.pi-lon[None, :])*u.rad, dec[:, None]*u.rad)
    cell = np.searchsorted(sky['left'], pixel, side='right') - 1
    covered = (cell >= 0) & (pixel < sky['right'][cell])
    image = np.zeros(pixel.shape)
    image[covered] = density[cell[covered]]

    fig = Figure(figsize=(9, 5), layout='constrained')
    ax = fig.add_subplot(projection='mollweide')
    peak = density.max()
    mesh = ax.pcolormesh(lon_edges, dec_edges, image, cmap='magma', norm=LogNorm(peak/1000, peak))
    ax.set_title(f'{event_id} · GW sky localization')
    ax.set_xticks(np.deg2rad(np.arange(-150, 151, 30)),
                  [f'{ra}°' for ra in range(330, 0, -30)])
    ax.tick_params(axis='x', colors='white')
    ax.set_xlabel('Right ascension / Declination (ICRS)')
    ax.grid(color='white', alpha=0.3)
    fig.colorbar(mesh, ax=ax, shrink=0.65, label='Probability density (sr⁻¹)')
    temp_png_path = png_path.with_suffix('.png.tmp')
    fig.savefig(temp_png_path, format='png', dpi=150)
    temp_png_path.replace(png_path)
