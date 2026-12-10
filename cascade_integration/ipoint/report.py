"""Exceptions found while mapping: what was skipped, guessed or cleaned, one row each."""

from __future__ import annotations

import csv
import io
import json
import os
from collections import Counter
from dataclasses import dataclass, field

# Severity: "skipped" = the row was not imported; "changed" = imported with a guess or cleanup;
# "note" = imported as is, but something there is not carried over (worth a look).
SEVERITIES = ("skipped", "changed", "note")


@dataclass
class Exceptions:
	rows: list[dict] = field(default_factory=list)

	def add(
		self, stage: str, severity: str, kind: str, source_id: str = "", name: str = "", detail: str = ""
	):
		assert severity in SEVERITIES, severity
		self.rows.append(
			{
				"stage": stage,
				"severity": severity,
				"kind": kind,
				"source_id": source_id,
				"name": name,
				"detail": detail,
			}
		)

	def counts(self) -> dict[str, int]:
		c = Counter(f"{r['stage']} / {r['severity']} / {r['kind']}" for r in self.rows)
		return dict(sorted(c.items()))

	def to_csv(self) -> str:
		buf = io.StringIO()
		w = csv.DictWriter(buf, fieldnames=["stage", "severity", "kind", "source_id", "name", "detail"])
		w.writeheader()
		w.writerows(self.rows)
		return buf.getvalue()


def write_csv(path: str, rows: list[dict], fieldnames: list[str] | None = None):
	os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
	fieldnames = fieldnames or (list(rows[0].keys()) if rows else ["empty"])
	with open(path, "w", encoding="utf-8-sig", newline="") as f:
		w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
		w.writeheader()
		w.writerows(rows)


def write_report(
	folder: str, summary: dict, exceptions: Exceptions, extra: dict[str, list[dict]] | None = None
):
	"""summary.json, summary.md, exceptions.csv and any extra tables (open_ar.csv, mapping CSVs)."""
	os.makedirs(folder, exist_ok=True)
	summary = {**summary, "exceptions": exceptions.counts()}
	with open(os.path.join(folder, "summary.json"), "w") as f:
		json.dump(summary, f, indent=1, default=str)
	with open(os.path.join(folder, "summary.md"), "w") as f:
		f.write(summary_markdown(summary))
	with open(os.path.join(folder, "exceptions.csv"), "w", encoding="utf-8-sig", newline="") as f:
		f.write(exceptions.to_csv())
	for name, rows in (extra or {}).items():
		write_csv(os.path.join(folder, name), rows)


def summary_markdown(summary: dict) -> str:
	out = [f"# iPoint import {'dry run' if summary.get('dry_run') else 'run'}", ""]
	for k in ("source", "stages", "started", "finished"):
		if summary.get(k):
			out.append(f"* {k}: {summary[k]}")
	cols = (
		("would create", "would update", "unchanged")
		if summary.get("dry_run")
		else ("created", "updated", "unchanged", "failed")
	)
	out += [
		"",
		"| Record | Planned | " + " | ".join(c.capitalize() for c in cols) + " |",
		"| --- | ---: |" + " ---: |" * len(cols),
	]
	for doctype, c in (summary.get("records") or {}).items():
		out.append(
			f"| {doctype} | {c.get('planned', 0)} | " + " | ".join(str(c.get(k, 0)) for k in cols) + " |"
		)
	if summary.get("checks"):
		out += ["", "## Checks", ""]
		out += [f"* {k}: {v}" for k, v in summary["checks"].items()]
	out += ["", "## Exceptions (stage / severity / kind: rows)", ""]
	out += [f"* {k}: {v}" for k, v in (summary.get("exceptions") or {}).items()]
	return "\n".join(out) + "\n"
