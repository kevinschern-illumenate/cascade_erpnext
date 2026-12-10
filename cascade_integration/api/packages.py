# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Package APIs: preview a package, add it to a quotation room, copy or remove it.

Adding a package writes real Quotation Item rows that share one package instance ID.
Editing the package afterwards never changes a quote already built from it, because the
rows are plain lines with their own item, qty and rate.

The quantity and labor rules live in ``package_engine`` (pure Python, unit tested).
This module only loads data, prices the lines and writes them.
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt

from cascade_integration.cascade_integration.package_engine import Expansion, PackageError, expand_package

PACKAGE = "CI Package"


# ---------------------------------------------------------------------------
# Loading


def _package_dict(doc) -> dict:
	return {
		"name": doc.name,
		"package_name": doc.package_name,
		"system": doc.system,
		"components": [
			{
				"component_type": r.component_type,
				"item": r.item,
				"package": r.package,
				"qty": r.qty,
				"qty_rule": r.qty_rule,
				"phase": r.phase,
				"labor_hours": r.labor_hours,
				"use_item_labor": r.use_item_labor,
				"optional": r.optional,
				"alternate_group": r.alternate_group,
				"notes": r.notes,
				"task": r.task,
				"skill": r.skill,
				"task_notes": r.task_notes,
			}
			for r in doc.components
		],
		"labor": [
			{
				"phase": r.phase,
				"hours": r.hours,
				"basis": r.basis,
				"description": r.description,
				"skill": r.skill,
				"notes": r.notes,
			}
			for r in doc.labor
		],
	}


def _load_graph(root) -> tuple[dict, dict[str, dict], dict[str, dict]]:
	"""The root package dict, every nested package it reaches, and the item info they need."""
	root_dict = _package_dict(root)
	packages: dict[str, dict] = {}
	queue = [root_dict]
	item_codes: set[str] = set()
	while queue:
		pkg = queue.pop()
		for row in pkg["components"]:
			if row["component_type"] == "Package" and row["package"]:
				if row["package"] not in packages and row["package"] != root_dict["name"]:
					if not frappe.db.exists(PACKAGE, row["package"]):
						raise PackageError(_("Nested package {0} was not found").format(row["package"]))
					child = _package_dict(frappe.get_doc(PACKAGE, row["package"]))
					packages[child["name"]] = child
					queue.append(child)
			elif row["item"]:
				item_codes.add(row["item"])
	packages.setdefault(root_dict["name"], root_dict)
	return root_dict, packages, _item_info(item_codes)


def _item_info(item_codes: set[str]) -> dict[str, dict]:
	if not item_codes:
		return {}
	info = {}
	rows = frappe.get_all(
		"Item",
		filters={"name": ["in", list(item_codes)]},
		fields=["name", "item_name", "stock_uom", "ci_system", "description"],
	)
	whole = {
		u.name
		for u in frappe.get_all(
			"UOM", filters={"name": ["in", [r.stock_uom for r in rows]], "must_be_whole_number": 1}
		)
	}
	labor = frappe.get_all(
		"CI Item Labor",
		filters={"parent": ["in", list(item_codes)], "parenttype": "Item"},
		fields=["parent", "task", "phase", "hours", "skill", "notes"],
		order_by="idx",
	)
	for r in rows:
		info[r.name] = {
			"whole_number": r.stock_uom in whole,
			"system": r.ci_system,
			"labor": [],
			"item_name": r.item_name,
			"uom": r.stock_uom,
			"description": r.description,
		}
	for row in labor:
		info[row.parent]["labor"].append(
			{
				"task": row.task,
				"phase": row.phase,
				"hours": flt(row.hours),
				"skill": row.skill,
				"notes": row.notes,
			}
		)
	return info


def _phases() -> dict[str, dict]:
	return {
		p.name: p
		for p in frappe.get_all(
			"CI Phase", fields=["name", "labor_item", "cost_per_hour", "sort_order"], order_by="sort_order"
		)
	}


# ---------------------------------------------------------------------------
# Pricing


def _selling_price_list(price_list: str | None = None) -> str | None:
	return (
		price_list
		or frappe.db.get_single_value("Selling Settings", "selling_price_list")
		or "Standard Selling"
	)


def _buying_price_list() -> str | None:
	return frappe.db.get_single_value("Buying Settings", "buying_price_list") or "Standard Buying"


def _price(item_code: str, price_list: str | None) -> float:
	if not price_list:
		return 0.0
	return flt(
		frappe.db.get_value(
			"Item Price",
			{"item_code": item_code, "price_list": price_list},
			"price_list_rate",
			order_by="valid_from desc",
		)
	)


def item_cost(item_code: str) -> float:
	"""Unit cost for margin: buying price list, then valuation rate, then last purchase rate."""
	cost = _price(item_code, _buying_price_list())
	if cost:
		return cost
	valuation, last = frappe.db.get_value("Item", item_code, ["valuation_rate", "last_purchase_rate"]) or (
		0,
		0,
	)
	return flt(valuation) or flt(last)


def priced_lines(
	expansion: Expansion, items: dict, price_list: str | None, package_name: str, system: str | None = None
) -> list[dict]:
	"""Material lines then one labor line per phase, each with sell rate and unit cost.

	Labor lines take the package's system, so totals by system include their labor.
	"""
	phases = _phases()
	lines = []
	for m in expansion.materials:
		info = items.get(m.item_code, {})
		rate = _price(m.item_code, price_list)
		cost = item_cost(m.item_code)
		lines.append(
			{
				"line_type": "Material",
				"item_code": m.item_code,
				"item_name": info.get("item_name"),
				"uom": info.get("uom"),
				"description": m.description,
				"qty": m.qty,
				"rate": rate,
				"amount": flt(rate * m.qty, 2),
				"unit_cost": cost,
				"cost_amount": flt(cost * m.qty, 2),
				"phase": m.phase,
				"system": m.system,
				"is_alternative": int(m.is_alternative),
			}
		)
	ordered = sorted(
		expansion.labor_hours.items(), key=lambda kv: cint((phases.get(kv[0]) or {}).get("sort_order"))
	)
	for phase, hours in ordered:
		ph = phases.get(phase)
		if not ph or not ph.labor_item:
			frappe.throw(_("Phase {0} has no Labor Item. Set one on the CI Phase record.").format(phase))
		rate = _price(ph.labor_item, price_list)
		cost = flt(ph.cost_per_hour)
		hours = flt(hours, 2)
		lines.append(
			{
				"line_type": "Labor",
				"item_code": ph.labor_item,
				"item_name": _("{0} labor").format(phase),
				"uom": "Hour",
				"description": _("{0} labor: {1}").format(phase, package_name),
				"qty": hours,
				"rate": rate,
				"amount": flt(rate * hours, 2),
				"unit_cost": cost,
				"cost_amount": flt(cost * hours, 2),
				"phase": phase,
				"system": system,
				"is_alternative": 0,
			}
		)
	return lines


def _totals(lines: list[dict]) -> dict:
	counted = [line for line in lines if not line["is_alternative"]]
	sell = flt(sum(line["amount"] for line in counted), 2)
	cost = flt(sum(line["cost_amount"] for line in counted), 2)
	return {
		"sell": sell,
		"cost": cost,
		"margin_pct": flt((sell - cost) / sell * 100, 1) if sell else 0,
		"labor_hours": flt(sum(line["qty"] for line in counted if line["line_type"] == "Labor"), 2),
		"material_sell": flt(sum(line["amount"] for line in counted if line["line_type"] == "Material"), 2),
		"labor_sell": flt(sum(line["amount"] for line in counted if line["line_type"] == "Labor"), 2),
	}


def summarize_package(doc) -> dict:
	"""One unit, one zone: labor hours, sell, cost and margin, for the package form."""
	root, packages, items = _load_graph(doc)
	expansion = expand_package(root, packages, items, units=1, zones=1)
	lines = priced_lines(expansion, items, _selling_price_list(), doc.package_name, doc.system)
	t = _totals(lines)
	return {
		"total_labor_hours": t["labor_hours"],
		"material_sell": t["material_sell"],
		"labor_sell": t["labor_sell"],
		"estimated_sell": t["sell"],
		"estimated_cost": t["cost"],
		"margin_pct": t["margin_pct"],
	}


def _expand(package: str, units, zones, run_length_ft, include_optional, price_list):
	doc = frappe.get_doc(PACKAGE, package)
	doc.check_permission("read")
	if doc.disabled:
		frappe.throw(_("Package {0} is disabled.").format(package))
	root, packages, items = _load_graph(doc)
	try:
		expansion = expand_package(
			root,
			packages,
			items,
			units=flt(units) or 1,
			zones=cint(zones) or 1,
			run_length_ft=flt(run_length_ft) or None,
			include_optional=bool(cint(include_optional)),
		)
	except PackageError as e:
		frappe.throw(str(e))
	return doc, priced_lines(expansion, items, price_list, doc.package_name, doc.system), task_rows(expansion)


def task_rows(expansion: Expansion) -> list[dict]:
	"""The job tasks of one expansion, in phase order, as plain dicts."""
	order = {name: cint(p.sort_order) for name, p in _phases().items()}
	tasks = sorted(expansion.tasks, key=lambda t: order.get(t.phase, 999))
	return [
		{
			"task": t.title,
			"phase": t.phase,
			"hours": flt(t.hours, 2),
			"skill": t.skill,
			"notes": t.notes,
			"package": t.source_package,
			"item_code": t.item_code,
			"quantity": flt(t.quantity, 3) if t.quantity else None,
		}
		for t in tasks
	]


# ---------------------------------------------------------------------------
# Whitelisted


@frappe.whitelist()
def preview_package(package: str, units=1, zones=1, run_length_ft=None, include_optional=0, price_list=None):
	price_list = _selling_price_list(price_list)
	_doc, lines, tasks = _expand(package, units, zones, run_length_ft, include_optional, price_list)
	currency = frappe.db.get_value("Price List", price_list, "currency") if price_list else None
	return {"lines": lines, "tasks": tasks, "currency": currency, **_totals(lines)}


def _draft_quotation(quotation: str):
	doc = frappe.get_doc("Quotation", quotation)
	doc.check_permission("write")
	if doc.docstatus != 0:
		frappe.throw(_("Only a draft quotation can be changed."))
	return doc


def append_lines(quotation, lines: list[dict], location: str | None, package: str | None, instance: str):
	for line in lines:
		quotation.append(
			"items",
			{
				"item_code": line["item_code"],
				"item_name": line["item_name"],
				"description": line["description"] or line["item_name"],
				"qty": line["qty"],
				"uom": line["uom"],
				"stock_uom": line["uom"],
				"conversion_factor": 1,
				"price_list_rate": line["rate"],
				"rate": line["rate"],
				"is_alternative": line["is_alternative"],
				"ci_location": location,
				"ci_system": line["system"],
				"ci_phase": line["phase"],
				"ci_package": package,
				"ci_package_instance": instance,
				"ci_line_type": line["line_type"],
				"ci_unit_cost": line["unit_cost"],
			},
		)


def expand_into(
	doc, package: str, location: str | None = None, units=1, zones=1, run_length_ft=None, include_optional=0
):
	"""Append one package's lines to a quotation document (saved or not). Returns the totals."""
	if location and not frappe.db.exists("CI Location", location):
		frappe.throw(_("Location {0} was not found.").format(location))
	price_list = _selling_price_list(doc.selling_price_list)
	pkg, lines, tasks = _expand(package, units, zones, run_length_ft, include_optional, price_list)
	instance = frappe.generate_hash(length=10)
	append_lines(doc, lines, location, pkg.name, instance)
	for task in tasks:
		doc.append("ci_tasks", {**task, "location": location, "package_instance": instance})
	return {"instance": instance, "lines": len(lines), "tasks": len(tasks), **_totals(lines)}


@frappe.whitelist(methods=["POST"])
def add_package(
	quotation: str,
	package: str,
	location: str | None = None,
	units=1,
	zones=1,
	run_length_ft=None,
	include_optional=0,
) -> dict[str, Any]:
	"""Expand ``package`` into ``quotation`` for one room. Returns the instance ID and totals."""
	doc = _draft_quotation(quotation)
	result = expand_into(doc, package, location, units, zones, run_length_ft, include_optional)
	doc.save()
	return result


@frappe.whitelist(methods=["POST"])
def remove_package_instance(quotation: str, instance: str) -> int:
	doc = _draft_quotation(quotation)
	keep = [row for row in doc.items if row.ci_package_instance != instance]
	removed = len(doc.items) - len(keep)
	doc.set("items", keep)
	doc.set("ci_tasks", [t for t in doc.get("ci_tasks") or [] if t.package_instance != instance])
	for table in ("items", "ci_tasks"):
		for i, row in enumerate(doc.get(table), 1):
			row.idx = i
	doc.save()
	return removed


@frappe.whitelist(methods=["POST"])
def copy_room(quotation: str, from_location: str, to_locations: str | list) -> int:
	"""Copy every line of one room to other rooms, each package getting a new instance ID."""
	doc = _draft_quotation(quotation)
	targets = frappe.parse_json(to_locations) if isinstance(to_locations, str) else to_locations
	source = [row for row in doc.items if row.ci_location == from_location]
	if not source:
		frappe.throw(_("{0} has no lines to copy.").format(from_location))
	skip = {
		"name",
		"idx",
		"parent",
		"parentfield",
		"parenttype",
		"doctype",
		"creation",
		"modified",
		"owner",
		"modified_by",
	}
	count = 0
	for target in targets or []:
		if target == from_location:
			continue
		new_ids: dict[str, str] = {}
		for row in source:
			data = {k: v for k, v in row.as_dict().items() if k not in skip}
			data["ci_location"] = target
			if row.ci_package_instance:
				data["ci_package_instance"] = new_ids.setdefault(
					row.ci_package_instance, frappe.generate_hash(length=10)
				)
			doc.append("items", data)
			count += 1
		for task in [t for t in doc.get("ci_tasks") or [] if t.location == from_location]:
			data = {k: v for k, v in task.as_dict().items() if k not in skip and k != "task_link"}
			data["location"] = target
			if task.package_instance:
				data["package_instance"] = new_ids.setdefault(
					task.package_instance, frappe.generate_hash(length=10)
				)
			doc.append("ci_tasks", data)
	doc.save()
	return count
