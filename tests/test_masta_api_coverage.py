"""Check metadata geometry, complete pagination and the absence of FITS requests."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

import requests

EXAMPLE = Path(__file__).resolve().parents[1] / 'examples/masta_api/find_images.py'


class MetadataCoverageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name) / "metadata_query"
        self.row = {
            "id": "2026101223000000852",
            "localAddr": "http://files.example/image.FITS",
            "rarange": "198.52029750188487,204.23196406676433",
            "decRange": "45.847500015574184,49.55336099894752",
            "foVF": "((204.06267,45.84750),(204.23196,49.55336),(198.52030,49.53804),(198.73591,45.85312))",
        }
        self.rows = [self.row]
        self.calls = []

    def run_example(self, ra=201.37264047657902, dec=47.73098654398827):
        def send(session, request, **kwargs):
            self.calls.append(request)
            # Any attempt to fetch a FITS header or image fails this test.
            self.assertEqual(request.method, "POST")
            self.assertNotIn("Range", request.headers)
            form = parse_qs(request.body)
            page = int(form["pageNo"][0])
            rows = self.rows[(page-1)*100:page*100]
            response = requests.Response()
            response.status_code = 200
            response.request = request
            response.raw = io.BytesIO(json.dumps({"code": 0, "data": {
                "total": len(self.rows), "list": rows}}).encode())
            return response

        argv = ["--start", "2026-10-12T23:09:00Z", "--end", "2026-10-12T23:10:00Z",
                "--ra", str(ra), "--dec", str(dec), "--output-dir", str(self.output)]
        with (patch.object(requests.Session, 'send', send),
              patch.object(sys, 'argv', [str(EXAMPLE), *argv]), redirect_stdout(io.StringIO())):
            runpy.run_path(str(EXAMPLE), run_name='__main__')
        return json.loads((self.output / "availability.json").read_text())

    def test_known_archive_footprint_without_fits_requests(self):
        report = self.run_example()
        self.assertIs(report["available"], True)
        self.assertEqual(report["covered_candidates"], 1)
        self.assertEqual(report["coverage_basis"], "archive_metadata")
        self.assertIs(report["fits_time_verified"], False)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual({p.name for p in self.output.iterdir()}, {"metadata.json", "availability.json"})

    def test_bbox_is_only_a_coarse_filter(self):
        self.row.update(rarange="9,11", decRange="29,31",
                        foVF="((10,31),(11,30),(10,29),(9,30))")
        report = self.run_example(10.9, 30.9)
        self.assertIs(report["available"], False)
        self.assertEqual(report["candidates"][0]["status"], "outside_footprint")

    def test_missing_or_degenerate_metadata_stays_unknown(self):
        missing = dict(self.row)
        del missing["rarange"]
        self.rows = [missing, dict(self.row, rarange="201,201"), dict(self.row, foVF=None)]
        report = self.run_example()
        self.assertIsNone(report["available"])
        self.assertEqual(report["unknown_candidates"], 3)

    def test_crossed_footprint_is_not_reported_as_coverage(self):
        self.row.update(rarange="9,11", decRange="29,31",
                        foVF="((9,29),(11,31),(9,31),(11,29))")
        report = self.run_example(10, 30)
        self.assertIsNone(report["available"])
        self.assertEqual(report["candidates"][0]["status"], "unknown")

    def test_footprint_crossing_ra_zero(self):
        self.row.update(rarange="359,1", decRange="29,31",
                        foVF="((359,29),(1,29),(1,31),(359,31))")
        self.assertIs(self.run_example(0, 30)["available"], True)

    def test_all_metadata_pages_are_read(self):
        self.rows = [dict(self.row, id=str(i)) for i in range(101)]
        report = self.run_example()
        self.assertEqual(report["covered_candidates"], 101)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(json.loads((self.output / "metadata.json").read_text())), 101)


if __name__ == "__main__":
    unittest.main()
