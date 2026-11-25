"""Exercise the completion signal and recover an injected transient end to end."""
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from astropy.table import Table
from astropy.io import fits

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
from analyze_masta import wait_for_images


class WorkflowTests(unittest.TestCase):
    def test_waits_for_matching_delivery_before_analyzing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            request = dict(event_id='MS260629a', request_id='one', status='ready')
            (root/'request.json').write_text(json.dumps(request))
            ready = root/'ready.json'
            ready.write_text(json.dumps(dict(event_id='wrong', request_id='wrong')))
            def deliver(_):
                analysis.assert_not_called()
                ready.write_text(json.dumps(dict(event_id='MS260629a', request_id='one',
                                                 science_dir='science', reference_dir='reference')))
            with patch('analyze_masta.analyze') as analysis, patch('analyze_masta.time.sleep', side_effect=deliver) as sleep:
                wait_for_images(root/'request.json', ready, root/'analysis')
            sleep.assert_called_once()
            analysis.assert_called_once_with(root/'request.json', root/'science', root/'reference',
                                             root/'analysis', 11.25, 5, expected_request_id='one')

    def test_completed_request_is_not_analyzed_again(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'request.json').write_text(json.dumps(dict(status='ready', request_id='one')))
            (root/'summary.json').write_text(json.dumps(dict(request_id='one')))
            with patch('analyze_masta.analyze') as analysis:
                wait_for_images(root/'request.json', root/'absent.json', root)
            analysis.assert_not_called()

    def test_simulated_gw_signal_fits_and_transient_recovery(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)/'demo'
            result = subprocess.run([sys.executable, str(ROOT/'examples/masta_minimal/run_demo.py'),
                                     '--output-dir', str(output), '--delay-seconds', '1'],
                                    capture_output=True, text=True, timeout=120,
                                    env=dict(os.environ, MPLCONFIGDIR='/tmp/masta-matplotlib'))
            self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
            self.assertIn('Waiting for telescope completion signal', result.stdout)
            self.assertIn('SIMULATION: images finished', result.stdout)
            truth = json.loads((output/'delivery/truth.json').read_text())
            table = Table.read(output/'analysis/candidates.csv')
            summary = json.loads((output/'analysis/summary.json').read_text())
            self.assertEqual(len(summary['images']), 2)
            for row in summary['images']:
                self.assertEqual(row['status'], 'analyzed')
                self.assertEqual(len(row['references']), 2)
                self.assertEqual(row['alignment_method'], 'median_star_shift')
                self.assertGreaterEqual(row['alignment_stars'], 3)
                self.assertAlmostEqual(row['scale'], 1.2, delta=.01)
                rows = table[table['science'] == row['science']]
                distance = np.hypot(rows['x']-truth['transient_x'], rows['y']-truth['transient_y'])
                peak = rows[np.argmin(distance)]
                self.assertLess(distance.min(), 1)
                self.assertEqual(peak['sign'], 1)
                self.assertGreater(peak['snr'], 5)
                self.assertAlmostEqual(peak['difference_flux']/truth['difference_flux_adu_per_second'], 1, delta=.02)
                self.assertAlmostEqual(peak['ra_deg'], truth['ra_deg'], places=5)
                self.assertTrue((Path(row['products'])/'comparison.png').exists())

            # Replay a mixed delivery: a RAW without WCS must not end the batch.
            science_dir = output/'delivery/science'
            pixels, header = fits.getdata(science_dir/'science_0.fits', header=True)
            del header['CTYPE1'], header['CTYPE2']
            fits.writeto(science_dir/'a_raw.fits', pixels, header)
            local_output = output/'local_fits'
            local = subprocess.run([sys.executable, str(ROOT/'src/analyze_masta.py'),
                                    '--science', str(science_dir), '--reference', str(output/'delivery/reference'),
                                    '--trigger-utc', '2026-06-29T15:06:58Z', '--output-dir', str(local_output)],
                                   capture_output=True, text=True, timeout=120,
                                   env=dict(os.environ, MPLCONFIGDIR='/tmp/masta-matplotlib'))
            self.assertEqual(local.returncode, 0, local.stdout+local.stderr)
            review = json.loads((local_output/'summary.json').read_text())
            self.assertEqual([row['status'] for row in review['images']],
                             ['invalid_science_wcs', 'analyzed', 'analyzed'])
            self.assertEqual((local_output/'candidates.csv').read_bytes(),
                             (output/'analysis/candidates.csv').read_bytes())


if __name__ == '__main__':
    unittest.main()
