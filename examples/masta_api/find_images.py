"""Query MASTA metadata and check an ICRS position against archive footprints."""
import argparse
import ast
import json
from math import ceil
from pathlib import Path

import astropy.units as u
from astropy.coordinates import SkyCoord
from astropy.time import Time
import numpy as np
import requests

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--start", required=True, help="Requested UTC start")
parser.add_argument("--end", required=True, help="Requested UTC end")
parser.add_argument("--ra", required=True, type=float, help="ICRS RA in degrees")
parser.add_argument("--dec", required=True, type=float, help="ICRS Dec in degrees")
parser.add_argument("--site", default="冷湖站")
parser.add_argument("--sensor")
parser.add_argument("--query-offset-hours", type=float, default=0,
                    help="API clock offset from UTC; June 2026 needs -8")
parser.add_argument("--output-dir", required=True, type=Path)
args = parser.parse_args()

start, end = Time(args.start), Time(args.end)
offset = args.query_offset_hours * u.hour
target = SkyCoord(args.ra, args.dec, unit="deg", frame="icrs")
ra, dec = target.ra.deg, target.dec.deg
target_vector = target.cartesian.xyz.value

# Set up the session and query conditions.
session = requests.Session()
session.trust_env = False

form = {
    "site": args.site,
    "epoch[0]": (start + offset).strftime("%Y-%m-%d %H:%M:%S"),
    "epoch[1]": (end + offset).strftime("%Y-%m-%d %H:%M:%S"),
    "pageNo": 1,
    "pageSize": 100,
}
if args.sensor:
    form["sensor"] = args.sensor

# Query the MASTA metadata API for archive records
SEARCH_URL = "http://180.8.128.150:19098/admin-api/biz/search"

# The first page tells us how many pages to read.
response = session.post(SEARCH_URL, data=form, timeout=30)
response.raise_for_status()
data = response.json()["data"]
rows = data["list"]
total = data["total"]
print(f"Queried page 1: {len(rows)} records; total={total}.", flush=True)

page_count = ceil(total / 100)
for page in range(2, page_count + 1):
    form["pageNo"] = page
    response = session.post(SEARCH_URL, data=form, timeout=30)
    response.raise_for_status()
    rows.extend(response.json()["data"]["list"])
    print(f"Queried page {page}/{page_count}.", flush=True)

session.close()

# First exclude positions outside the archive's RA/Dec ranges.
candidates = []
for row in rows:
    result = {"archive_id": row["id"], "url": row.get("localAddr")}

    try:
        ra_min, ra_max = map(float, row["rarange"].split(","))
        dec_min, dec_max = map(float, row["decRange"].split(","))
        bounds = [ra_min, ra_max, dec_min, dec_max]
        if not np.isfinite(bounds).all() or ra_min == ra_max or dec_min >= dec_max:
            raise ValueError("Missing or degenerate RA/Dec ranges.")

        # A range such as 359 to 1 degrees crosses RA zero.
        in_ra = ra_min <= ra <= ra_max if ra_min <= ra_max else ra >= ra_min or ra <= ra_max
        if not (in_ra and dec_min <= dec <= dec_max):
            result["status"] = "outside_range"
            candidates.append(result)
            continue

        # Check the four-corner footprint on the celestial sphere.
        corners = np.array(ast.literal_eval(row["foVF"]), dtype=float)
        if corners.shape != (4, 2):
            raise ValueError("Missing or incomplete four-corner footprint.")
        vertices = SkyCoord(corners[:, 0], corners[:, 1], unit="deg").cartesian.xyz.value.T

        # Edge normals point into a valid convex footprint.
        normals = np.cross(vertices, np.roll(vertices, -1, axis=0))
        sides = normals @ vertices.sum(axis=0)
        if np.all(sides < 0):
            normals = -normals
            sides = -sides
        if not np.all(sides > 0):
            raise ValueError("Degenerate or unordered footprint.")
        normals /= np.linalg.norm(normals, axis=1)[:, None]
        if not np.all(vertices @ normals.T >= -1e-10):
            raise ValueError("Non-convex footprint.")

        inside = bool(np.all(normals @ target_vector >= -1e-10))
        result["status"] = "covered" if inside else "outside_footprint"

    except (KeyError, TypeError, ValueError, SyntaxError) as exc:
        result.update(status="unknown", reason=str(exc))

    candidates.append(result)

# Summarize archive coverage; FITS UTC and WCS have not been verified.
covered = sum(row["status"] == "covered" for row in candidates)
unknown = sum(row["status"] == "unknown" for row in candidates)
available = False
if covered:
    available = True
elif unknown:
    available = None

report = {
    "available": available,
    "covered_candidates": covered,
    "unknown_candidates": unknown,
    "coverage_basis": "archive_metadata",
    "fits_time_verified": False,
    "requested_interval_utc": [start.isot, end.isot],
    "query_interval": [form["epoch[0]"], form["epoch[1]"]],
    "query_offset_hours": args.query_offset_hours,
    "target_icrs_deg": [float(ra), float(dec)],
    "candidates": candidates,
}

args.output_dir.mkdir(parents=True, exist_ok=True)
(args.output_dir / "metadata.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n")
report_path = args.output_dir / "availability.json"
report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")

print(f"Metadata availability: {available}; covered={covered}; unknown={unknown}")
print(f"Report: {report_path}")