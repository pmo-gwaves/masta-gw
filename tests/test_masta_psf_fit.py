"""A fitted centroid must not depend on tiny catalogue-coordinate perturbations."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from masta_psf import trail,fit_star


class PSFFitTests(unittest.TestCase):
    def setUp(self):
        yy,xx=np.mgrid[:101,:101]
        rng=np.random.default_rng(812)
        self.image=20000*trail(xx-50.2,yy-50.1,1.1,1.2,12,.02)+100+rng.normal(0,.4,xx.shape)

    def test_micro_pixel_catalogue_changes_leave_fit_identical(self):
        a=fit_star(self.image,50.1,50.2,24,[12,48])
        b=fit_star(self.image,50.100001,50.199999,24,[12,48])
        self.assertEqual(a,b)
        self.assertLess(abs(a['flux']/20000-1),.01)
        self.assertLess(abs(a['x']-50.2),.02)
        self.assertLess(abs(a['y']-50.1),.02)
        self.assertTrue(a['optimizer']['success'])

    def test_incomplete_or_flat_cutout_rejected(self):
        with self.assertRaisesRegex(ValueError,'complete finite'):fit_star(self.image,2,2,24,[12,48])
        with self.assertRaisesRegex(ValueError,'positive finite'):fit_star(np.ones((101,101)),50,50,24,[12,48])

    def test_nonconverged_solver_cannot_become_a_psf(self):
        failed=SimpleNamespace(success=False,message='maximum evaluations reached')
        with patch('masta_psf.least_squares',return_value=failed):
            with self.assertRaisesRegex(ValueError,'did not converge'):fit_star(self.image,50,50,24,[12,48])


if __name__=='__main__':unittest.main()
