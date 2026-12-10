# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Change orders: lines and tasks added or removed on a won job.

A CI Change Order is made against a submitted Sales Order. It lists lines to add (items or whole
packages, with their tasks) and lines to remove (rows of the order, or a whole package), each with
price and cost, plus a reason. Internal-error changes are not billable. When the client approves
it, submitting the change order:

* updates the Sales Order through ERPNext's own Update Items (new rows are tagged with the
  change order; removed packages' open tasks are cancelled),
* adds its tasks to the order's Job Tasks and, when the job already has a Project, creates them,
* and shows up as its own line on the next pay application's schedule of values.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from cascade_integration.api.job import create_job_tasks
from cascade_integration.api.packages import _expand, _price, _selling_price_list, item_cost

DOCTYPE = "CI Change Order"
LINE_FIELDS = ("ci_location", "ci_system", "ci_phase", "ci_line_type", "ci_package", "ci_package_instance")


def _draft(name: str):
	doc = frappe.get_doc(DOCTYPE, name)
	doc.check_permission("write")
	if doc.docstatus != 0:
		frappe.throw(_("Only a draft change order can be changed."))
	return doc


def _order(sales_order: str):
	so = frappe.get_doc("Sales Order", sales_order)
	if so.docstatus != 1:
		frappe.throw(_("Change orders are made against a submitted Sales Order."))
	if so.status in ("Closed", "Completed"):
		frappe.throw(_("Sales Order {0} is {1}.").format(so.name, _(so.status)))
	return so


# ---------------------------------------------------------------------------
# Document logic (called from the CI Change Order controller)


def calculate(doc):
	if doc.reason == "Internal Error":
		doc.billable = 0
	so = _order(doc.sales_order) if doc.sales_order else None
	rows = {r.name: r for r in so.items} if so else {}
	removing: dict[str, float] = {}
	price = cost = hours = 0.0
	for line in doc.items:
		if line.action == "Remove":
			row = rows.get(line.so_detail)
			if not row:
				frappe.throw(_("Row {0}: pick the Sales Order line to remove.").format(line.idx))
			line.item_code = row.item_code
			line.rate = row.rate
			line.uom = row.uom
			for f in ("location", "system", "phase", "line_type", "package", "package_instance"):
				line.set(f, row.get(f"ci_{f}"))
			if not line.unit_cost:
				line.unit_cost = flt(row.get("ci_unit_cost")) or item_cost(row.item_code)
			removing[row.name] = removing.get(row.name, 0) + flt(line.qty)
			if removing[row.name] > flt(row.qty) + 1e-9:
				frappe.throw(
					_("Row {0}: removes more of {1} than the order has ({2}).").format(
						line.idx, row.item_code, flt(row.qty)
					)
				)
			if flt(row.delivered_qty) and flt(row.qty) - removing[row.name] < flt(row.delivered_qty):
				frappe.throw(_("Row {0}: {1} was already delivered.").format(line.idx, row.item_code))
		else:
			if not line.rate and so:
				line.rate = _price(line.item_code, _selling_price_list(so.selling_price_list))
			if not line.unit_cost:
				line.unit_cost = item_cost(line.item_code)
		sign = -1 if line.action == "Remove" else 1
		line.amount = flt(sign * flt(line.qty) * flt(line.rate), 2)
		line.cost_amount = flt(sign * flt(line.qty) * flt(line.unit_cost), 2)
		price += line.amount
		cost += line.cost_amount
		if line.line_type == "Labor":
			hours += sign * flt(line.qty)
	doc.price_change = flt(price, 2) if cint(doc.billable) else 0
	doc.cost_change = flt(cost, 2)
	doc.hours_change = flt(hours, 2)
	if doc.docstatus == 0 and so:
		doc.original_contract = flt(so.net_total)
	doc.new_contract = flt(flt(doc.original_contract) + flt(doc.price_change), 2)
	doc.margin_pct = (
		flt((doc.price_change - doc.cost_change) / doc.price_change * 100, 2) if doc.price_change else 0
	)


def apply(doc):
	"""On approval: update the Sales Order, its job tasks and the project's tasks."""
	from erpnext.controllers.accounts_controller import update_child_qty_rate

	so = _order(doc.sales_order)
	removing: dict[str, float] = {}
	for line in doc.items:
		if line.action == "Remove":
			removing[line.so_detail] = removing.get(line.so_detail, 0) + flt(line.qty)
	adds = [line for line in doc.items if line.action == "Add"]

	trans = []
	for row in so.items:
		qty = flt(row.qty) - removing.get(row.name, 0)
		if qty <= 1e-9:
			continue  # left out: Update Items deletes the row
		trans.append(
			{
				"docname": row.name,
				"item_code": row.item_code,
				"qty": qty,
				"rate": row.rate,
				"uom": row.uom,
				"conversion_factor": row.conversion_factor,
				"delivery_date": str(row.delivery_date) if row.delivery_date else None,
				"description": row.description,
			}
		)
	for line in adds:
		trans.append(
			{
				"item_code": line.item_code,
				"qty": flt(line.qty),
				"rate": flt(line.rate) if cint(doc.billable) else 0,
				"uom": line.uom,
				"delivery_date": str(so.delivery_date) if so.delivery_date else None,
				"description": line.description or line.item_name,
			}
		)

	before = {row.name for row in so.items}
	if removing or adds:
		update_child_qty_rate("Sales Order", json.dumps(trans, default=str), so.name)
	so.reload()

	new_rows = [row for row in so.items if row.name not in before]
	for row, line in zip(new_rows, adds, strict=False):
		frappe.db.set_value(
			"Sales Order Item",
			row.name,
			{
				"ci_location": line.location,
				"ci_system": line.system,
				"ci_phase": line.phase,
				"ci_line_type": line.line_type or "Material",
				"ci_package": line.package,
				"ci_package_instance": line.package_instance,
				"ci_unit_cost": line.unit_cost,
				"ci_change_order": doc.name,
			},
		)

	# Packages taken off the job entirely: cancel their open tasks.
	remaining = {row.ci_package_instance for row in so.items if row.get("ci_package_instance")}
	gone = {line.package_instance for line in doc.items if line.action == "Remove" and line.package_instance}
	for instance in gone - remaining:
		for task in so.get("ci_tasks") or []:
			if task.package_instance == instance and task.task_link:
				status = frappe.db.get_value("Task", task.task_link, "status")
				if status and status not in ("Completed", "Cancelled"):
					frappe.db.set_value("Task", task.task_link, "status", "Cancelled")

	# New tasks: onto the order's Job Tasks tab, then into the project if there is one.
	added = []
	idx = len(so.get("ci_tasks") or [])
	for task in doc.tasks:
		idx += 1
		row = frappe.get_doc(
			{
				"doctype": "CI Job Task",
				"parent": so.name,
				"parenttype": "Sales Order",
				"parentfield": "ci_tasks",
				"idx": idx,
				**{
					f: task.get(f)
					for f in (
						"task",
						"location",
						"phase",
						"hours",
						"skill",
						"notes",
						"package",
						"package_instance",
						"item_code",
						"quantity",
					)
				},
			}
		)
		row.db_insert()
		added.append(row.name)
	if added and so.project:
		create_job_tasks(so.name)
		for name in added:
			task = frappe.db.get_value("CI Job Task", name, "task_link")
			if task:
				frappe.db.set_value("Task", task, "ci_change_order", doc.name)


# ---------------------------------------------------------------------------
# Whitelisted


@frappe.whitelist()
def order_lines(sales_order: str) -> list[dict]:
	"""The order's rows, for the Remove Lines dialog."""
	so = frappe.get_doc("Sales Order", sales_order)
	so.check_permission("read")
	labels = {}
	out = []
	for row in so.items:
		loc = row.get("ci_location")
		if loc and loc not in labels:
			labels[loc] = frappe.db.get_value("CI Location", loc, "short_path") or loc
		out.append(
			{
				"so_detail": row.name,
				"item_code": row.item_code,
				"item_name": row.item_name,
				"qty": flt(row.qty),
				"rate": flt(row.rate),
				"location": labels.get(loc) or "",
				"system": row.get("ci_system") or "",
				"package": row.get("ci_package") or "",
				"package_instance": row.get("ci_package_instance") or "",
			}
		)
	return out


@frappe.whitelist(methods=["POST"])
def add_package(
	change_order: str,
	package: str,
	location: str | None = None,
	units=1,
	zones=1,
	run_length_ft=None,
	include_optional=0,
) -> dict:
	doc = _draft(change_order)
	so = _order(doc.sales_order)
	pkg, lines, tasks = _expand(
		package, units, zones, run_length_ft, include_optional, _selling_price_list(so.selling_price_list)
	)
	instance = frappe.generate_hash(length=10)
	for line in lines:
		if line["is_alternative"]:
			continue
		doc.append(
			"items",
			{
				"action": "Add",
				"item_code": line["item_code"],
				"description": line["description"] or line["item_name"],
				"qty": line["qty"],
				"uom": line["uom"],
				"rate": line["rate"],
				"unit_cost": line["unit_cost"],
				"location": location,
				"system": line["system"],
				"phase": line["phase"],
				"line_type": line["line_type"],
				"package": pkg.name,
				"package_instance": instance,
			},
		)
	for task in tasks:
		doc.append("tasks", {**task, "location": location, "package_instance": instance})
	doc.save()
	return {"lines": len(lines), "tasks": len(tasks), "price_change": doc.price_change}


@frappe.whitelist(methods=["POST"])
def remove_lines(change_order: str, rows: str | list) -> int:
	"""Add Remove lines. rows: [{so_detail, qty}] (qty defaults to the whole row)."""
	doc = _draft(change_order)
	so = _order(doc.sales_order)
	by_name = {r.name: r for r in so.items}
	rows = frappe.parse_json(rows) if isinstance(rows, str) else rows
	for r in rows:
		row = by_name.get(r.get("so_detail"))
		if not row:
			continue
		doc.append(
			"items",
			{
				"action": "Remove",
				"so_detail": row.name,
				"item_code": row.item_code,
				"description": row.description,
				"qty": flt(r.get("qty")) or flt(row.qty),
				"rate": row.rate,
			},
		)
	doc.save()
	return len(rows)


@frappe.whitelist(methods=["POST"])
def remove_package(change_order: str, package_instance: str) -> int:
	doc = _draft(change_order)
	so = _order(doc.sales_order)
	rows = [{"so_detail": r.name} for r in so.items if r.get("ci_package_instance") == package_instance]
	if not rows:
		frappe.throw(_("That package is not on the order."))
	return remove_lines(change_order, rows)


@frappe.whitelist(methods=["POST"])
def set_status(change_order: str, status: str) -> str:
	if status not in ("Draft", "Sent", "Rejected"):
		frappe.throw(_("Not allowed"))
	doc = _draft(change_order)
	doc.db_set("status", status)
	return status


@frappe.whitelist(methods=["POST"])
def approve(change_order: str, approved_by: str, signature: str | None = None, approved_on=None) -> str:
	"""Record the client's approval and submit, which updates the job."""
	doc = _draft(change_order)
	doc.approved_by = approved_by
	doc.approved_on = getdate(approved_on or nowdate())
	if signature:
		doc.signature = signature
	doc.submit()
	return doc.name
