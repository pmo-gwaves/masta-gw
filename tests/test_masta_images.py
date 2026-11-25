"""Reference selection uses local observing nights, exposure times and WCS footprints."""
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
from astropy.io import fits
from astropy.coordinates import SkyCoord
from astropy.wcs import WCS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from masta_images import find_fits, previous_night, select_references, prepare_pair
from inspect_masta import inspect_image


def header(utc, ra=120):
    wcs = WCS(naxis=2)
    wcs.wcs.ctype = ['RA---TAN', 'DEC--TAN']
    wcs.wcs.crval = [ra, 30]
    wcs.wcs.crpix = [100.5, 100.5]
    wcs.wcs.cdelt = [-.01, .01]
    result = wcs.to_header()
    result.update(**{'DATE-OBS': utc, 'EXPTIME': 5, 'TIMESYS': 'UTC', 'TELESCOP': 'camera', 'FILTER': 'white'})
    return result


class ImageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.science = self.write('science.FITS', header('2026-06-29T18:00:00'))
        self.trigger = datetime(2026, 6, 29, 14, tzinfo=timezone.utc)

    def write(self, name, h):
        path = self.root/name
        fits.writeto(path, np.random.default_rng(4).normal(100, 2, (200, 200)), h)
        return path

    def test_midnight_does_not_split_observing_night(self):
        # 23:00 and 02:00 local belong to the same night starting June 29.
        a = previous_night(header('2026-06-29T15:00:00'))
        b = previous_night(header('2026-06-29T18:00:00'))
        self.assertEqual(a, b)
        self.assertEqual(a[0].isoformat(), '2026-06-28T12:00:00+08:00')
        self.assertEqual(a[1].isoformat(), '2026-06-29T12:00:00+08:00')

    def test_only_previous_night_overlapping_same_camera_and_filter(self):
        good = self.write('good.fits', header('2026-06-28T16:00:00'))
        far = self.write('far.fits', header('2026-06-28T16:00:00', ra=180))
        old = self.write('old.fits', header('2026-06-27T16:00:00'))
        same = self.write('same.fits', header('2026-06-29T16:00:00'))
        other_header = header('2026-06-28T16:00:00'); other_header['FILTER'] = 'r'
        other = self.write('other.fits', other_header)
        selected = select_references(fits.getheader(self.science), [good, far, old, same, other], self.trigger)
        self.assertEqual(selected, [good])
        self.assertIn(self.science, find_fits(self.root))

    def test_reference_exposure_must_end_before_trigger(self):
        path = self.write('reference.fits', header('2026-06-28T16:00:00'))
        trigger = datetime(2026, 6, 28, 16, 0, 3, tzinfo=timezone.utc)
        self.assertEqual(select_references(fits.getheader(self.science), [path], trigger), [])

    def test_missing_wcs_reference_does_not_hide_good_reference(self):
        h = header('2026-06-28T16:00:00')
        good = self.write('good.fits', h)
        del h['CTYPE1'], h['CTYPE2']
        raw = self.write('raw.fits', h)
        rejected = []
        selected = select_references(fits.getheader(self.science), [raw, good], self.trigger, rejected)
        self.assertEqual(selected, [good])
        self.assertEqual(rejected[0]['path'], str(raw.resolve()))

    def test_point_coverage_uses_wcs_instead_of_nominal_pointing(self):
        h = header('2026-06-29T18:00:00', ra=120)
        h.update(RA=123.0, DEC=30.0, RADECSYS='ICRS')
        path = self.write('offset.fits', h)
        target = SkyCoord(123, 30, unit='deg')
        row = inspect_image(path, target, pixels=False)
        self.assertEqual(row['target_coverage'], 'outside')
        self.assertGreater(row['nominal_offset_deg_assuming_degrees'], 2)
        del h['CTYPE1'], h['CTYPE2']
        raw = self.write('nominal_only.fits', h)
        self.assertEqual(inspect_image(raw, target, pixels=False)['target_coverage'], 'unknown')

    def test_same_grid_reprojection_keeps_image_and_masks_outside(self):
        path = self.root/'tall.fits'
        pixels = np.random.default_rng(4).normal(100, 2, (300, 200))
        fits.writeto(path, pixels, header('2026-06-29T18:00:00'))
        science, reference, _, _ = prepare_pair(path, [path])
        np.testing.assert_allclose(science[5:-5,5:-5], reference[5:-5,5:-5], atol=1e-9)


if __name__ == '__main__':
    unittest.main()
