# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Quotation hooks and the totals by room, system and phase.

``validate`` fills the unit cost on lines added by hand (package lines already carry one),
then sets each line's margin and the quote's cost, margin and labor hours.
"""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import flt

from cascade_integration.api.packages import item_cost

UNASSIGNED = "(No location)"


def _labor_items() -> dict[str, str]:
	return {
		p.labor_item: p.name
		for p in frappe.get_all("CI Phase", fields=["name", "labor_item"])
		if p.labor_item
	}


def validate(doc, method=None):
	labor_items = _labor_items()
	phase_cost = {
		p.name: flt(p.cost_per_hour) for p in frappe.get_all("CI Phase", fields=["name", "cost_per_hour"])
	}
	total_cost = total_sell = labor_hours = 0.0
	for row in doc.items:
		if not row.item_code:
			continue
		if not row.ci_line_type:
			row.ci_line_type = "Labor" if row.item_code in labor_items else "Material"
		if row.ci_line_type == "Labor" and not row.ci_phase:
			row.ci_phase = labor_items.get(row.item_code)
		if not row.ci_system:
			if row.ci_line_type == "Material":
				row.ci_system = frappe.get_cached_value("Item", row.item_code, "ci_system")
			elif row.ci_package:
				row.ci_system = frappe.get_cached_value("CI Package", row.ci_package, "system")
		if not row.ci_location and doc.get("ci_site"):
			row.ci_location = doc.ci_site
		if not flt(row.ci_unit_cost):
			row.ci_unit_cost = (
				phase_cost.get(row.ci_phase, 0) if row.ci_line_type == "Labor" else item_cost(row.item_code)
			)
		cost = flt(row.ci_unit_cost) * flt(row.qty)
		row.ci_margin_pct = flt((flt(row.amount) - cost) / flt(row.amount) * 100, 1) if flt(row.amount) else 0
		if row.is_alternative:
			continue
		total_cost += cost
		total_sell += flt(row.amount)
		if row.ci_line_type == "Labor":
			labor_hours += flt(row.qty)
	doc.ci_total_cost = flt(total_cost, 2)
	doc.ci_margin_pct = flt((total_sell - total_cost) / total_sell * 100, 1) if total_sell else 0
	doc.ci_labor_hours = flt(labor_hours, 2)


@frappe.whitelist()
def quote_summary(quotation: str) -> dict:
	"""Sell, cost, margin and labor hours grouped by room, by system and by phase."""
	doc = frappe.get_doc("Quotation", quotation)
	doc.check_permission("read")
	return summarize_rows(doc.items, doc.currency)


def summarize_rows(rows, currency=None) -> dict:
	groups = {"location": OrderedDict(), "system": OrderedDict(), "phase": OrderedDict()}
	for row in rows:
		if row.is_alternative:
			continue
		sell = flt(row.amount)
		cost = flt(row.ci_unit_cost) * flt(row.qty)
		hours = flt(row.qty) if row.ci_line_type == "Labor" else 0
		keys = {
			"location": row.ci_location or UNASSIGNED,
			"system": row.ci_system or _("(No system)"),
			"phase": row.ci_phase or _("(No phase)"),
		}
		for dim, key in keys.items():
			g = groups[dim].setdefault(key, {"key": key, "sell": 0.0, "cost": 0.0, "hours": 0.0, "lines": 0})
			g["sell"] += sell
			g["cost"] += cost
			g["hours"] += hours
			g["lines"] += 1
	labels = {}
	if groups["location"]:
		labels = dict(
			frappe.get_all(
				"CI Location",
				filters={"name": ["in", list(groups["location"])]},
				fields=["name", "short_path"],
				as_list=True,
			)
		)
	out = {"currency": currency}
	for dim, data in groups.items():
		rows_out = []
		for g in data.values():
			g["sell"], g["cost"], g["hours"] = flt(g["sell"], 2), flt(g["cost"], 2), flt(g["hours"], 2)
			g["margin_pct"] = flt((g["sell"] - g["cost"]) / g["sell"] * 100, 1) if g["sell"] else 0
			if dim == "location":
				g["label"] = labels.get(g["key"]) or g["key"]
			rows_out.append(g)
		out[dim] = rows_out
	return out


def group_by_location(doc) -> list[dict]:
	"""For the proposal print: rooms in tree order, each with its lines grouped by system."""
	order = {}
	names = {r.ci_location for r in doc.items if r.ci_location}
	if names:
		for loc in frappe.get_all(
			"CI Location",
			filters={"name": ["in", list(names)]},
			fields=["name", "lft", "location_name", "full_path"],
		):
			order[loc.name] = loc
	rooms: OrderedDict = OrderedDict()
	for row in sorted(doc.items, key=lambda r: ((order.get(r.ci_location) or {}).get("lft") or 10**9, r.idx)):
		key = row.ci_location or UNASSIGNED
		loc = order.get(row.ci_location) or {}
		room = rooms.setdefault(
			key,
			{
				"location": key,
				"title": loc.get("full_path") or key,
				"systems": OrderedDict(),
				"labor": [],
				"options": [],
				"total": 0.0,
			},
		)
		if row.is_alternative:
			room["options"].append(row)
			continue
		room["total"] += flt(row.amount)
		if row.ci_line_type == "Labor":
			room["labor"].append(row)
		else:
			room["systems"].setdefault(row.ci_system or _("Other"), []).append(row)
	return list(rooms.values())
