"""Independent geometry, map-format and probability conservation checks."""
import sys
import tempfile
import unittest
from pathlib import Path

import astropy_healpix as hp
import numpy as np
from astropy.io import fits

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from masta_skymap import read_skymap



class SkyMapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'map.fits'

    def write(self, mass=None, ordering='NESTED', uniq=None, coord='C'):
        mass = np.full(12, 1/12) if mass is None else np.asarray(mass)
        if uniq is not None:
            uniq = np.asarray(uniq, dtype=np.int64)
            level, _ = hp.uniq_to_level_ipix(uniq)
            density = mass / (4*np.pi/(12*4.**level))
            columns = [fits.Column(name='UNIQ', array=uniq, format='K'),
                       fits.Column(name='PROBDENSITY', array=density, format='D', unit='sr-1')]
        else:
            columns = [fits.Column(name='PROB', array=mass, format='D')]
        table = fits.BinTableHDU.from_columns(columns)
        table.header.update(PIXTYPE='HEALPIX', ORDERING=ordering, COORDSYS=coord)
        if uniq is None:
            table.header['NSIDE'] = int(np.sqrt(len(mass)/12))
        table.writeto(self.path, overwrite=True)
        return read_skymap(self.path)

    def test_ring_nested_and_multiorder_are_equivalent(self):
        values = np.arange(1, 193, dtype=float)
        values /= values.sum()
        grid = hp.HEALPix(nside=4, order='nested')
        nested = self.write(values)
        ring = self.write(values[grid.ring_to_nested(np.arange(192))], 'RING')
        multi = self.write(values, 'NUNIQ', hp.level_ipix_to_uniq(2, np.arange(192)))
        for result in [ring, multi]:
            np.testing.assert_array_equal(result['pixel'], nested['pixel'])
            np.testing.assert_allclose(result['mass'], nested['mass'], rtol=1e-14)

    def test_mixed_resolution_preserves_probability(self):
        uniq = np.r_[np.arange(5, 16), np.arange(16, 20)]
        mass = np.r_[np.full(11, 1/12), np.full(4, 1/48)]
        sky = self.write(mass, 'NUNIQ', uniq)
        self.assertAlmostEqual(sky['mass'].sum(), 1)
        self.assertEqual(len(sky['mass']), 15)

    def test_invalid_maps_fail(self):
        for mass in [np.zeros(12), np.full(12, np.nan), np.r_[-1, np.full(11, 2/11)]]:
            with self.assertRaises(ValueError):
                self.write(mass)
        for uniq in [[4, 4], [4, 16]]:
            with self.assertRaises(ValueError):
                self.write([.5, .5], 'NUNIQ', uniq)
        with self.assertRaises(ValueError):
            self.write(coord='G')


if __name__ == '__main__':
    unittest.main()
