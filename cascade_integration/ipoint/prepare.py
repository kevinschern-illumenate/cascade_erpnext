"""Make the upload for the import: only the files and columns the importer reads, zipped.

Runs with plain Python 3.10+ (no Frappe needed), for example on the laptop that has the
iPoint extract:

    python -m cascade_integration.ipoint.prepare "C:/Users/Kevin/Cascade ERPNext/extract" ipoint_catalog.zip --stages catalog
    python -m cascade_integration.ipoint.prepare "C:/Users/Kevin/Cascade ERPNext/extract" ipoint_history.zip --stages customers,projects,invoices

Or copy this one folder (``cascade_integration/ipoint``) anywhere and run ``python prepare.py``.

Keeping only the needed columns makes the zip small enough to attach to a CI Import Run, and
leaves out everything else iPoint stores (card-processing fields, portal passwords, sync
data). Optional mapping files (mapping_categories.csv, mapping_phases.csv) found in the
extract folder are copied in as they are.
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import sys
import zipfile

if __package__ in (None, ""):  # run as a plain script
	sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from cascade_integration.ipoint.source import COLUMNS, Source

FILES_BY_STAGE = {
	"catalog": [
		"items.csv",
		"packages.csv",
		"package_components.csv",
		"lookup_M_Labor_Rates.csv",
		"lookup_M_Vendors.csv",
	],
	"customers": ["customers.csv", "addresses.csv", "contact_attributes.csv"],
	"projects": ["customers.csv", "projects.csv", "invoices.csv"],
	# Invoices need the catalog's items to link lines to item codes.
	"invoices": [
		"items.csv",
		"lookup_M_Labor_Rates.csv",
		"lookup_M_Vendors.csv",
		"packages.csv",
		"package_components.csv",
		"customers.csv",
		"projects.csv",
		"invoices.csv",
		"invoice_lines.csv",
		"payments.csv",
		"payments_applied.csv",
	],
}
MAPPING_FILES = ("mapping_categories.csv", "mapping_phases.csv")


def prepare(
	extract: str, out: str, stages=("catalog", "customers", "projects", "invoices")
) -> dict[str, int]:
	src = Source(extract)
	wanted: list[str] = []
	for stage in stages:
		for name in FILES_BY_STAGE[stage]:
			if name not in wanted:
				wanted.append(name)
	counts: dict[str, int] = {}
	with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
		for name in wanted:
			if not src.has(name):
				raise SystemExit(f"{name} is missing from {extract}")
			cols = COLUMNS[name]
			buf = io.StringIO()
			w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
			w.writeheader()
			n = 0
			for row in src.rows(name):
				missing = [c for c in cols if c not in row]
				if missing and n == 0:
					print(f"  note: {name} has no column(s) {', '.join(missing)}; left blank")
				w.writerow({c: row.get(c, "") for c in cols})
				n += 1
			z.writestr(name, "\ufeff" + buf.getvalue())
			counts[name] = n
		for name in MAPPING_FILES:
			if src.has(name):
				z.writestr(name, "\ufeff" + _raw(src, name))
				counts[name] = -1
	return counts


def _raw(src: Source, name: str) -> str:
	rows = list(src.rows(name))
	if not rows:
		return ""
	buf = io.StringIO()
	w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
	w.writeheader()
	w.writerows(rows)
	return buf.getvalue()


def main(argv=None):
	ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
	ap.add_argument("extract", help="folder (or zip) with the iPoint CSV files")
	ap.add_argument("out", help="zip file to write")
	ap.add_argument("--stages", default="catalog,customers,projects,invoices")
	args = ap.parse_args(argv)
	stages = [s.strip() for s in args.stages.split(",") if s.strip()]
	counts = prepare(args.extract, args.out, stages)
	for name, n in counts.items():
		print(f"{name:32} {'copied' if n < 0 else f'{n:>8,} rows'}")
	print(f"Wrote {args.out} ({os.path.getsize(args.out) / 1e6:.1f} MB)")


if __name__ == "__main__":
	main()
