# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Every demo job, each at a different stage, for walking Cascade through the system.

    bench --site <site> execute cascade_integration.demo.scenarios.run

Loads the catalog, then builds the jobs in ``sample_data/demo_jobs.json`` plus the Henderson
job from ``demo_job.json``:

* Alvarez Residence: a draft quote (the sales story).
* Kim Residence: signed two days ago, tasks and board made, a change order waiting on the client.
* Henderson Residence: mid-job, three approved change orders, pay application 1 billed.
* Lakeview Dental: commercial, two pay applications billed, the first paid, time logged.
* Nguyen Residence: finished, everything delivered, paid, retainage released, project closed.

All names end in "(Demo)" and items start with DEMO- or LAB-, so they are easy to find and delete.
Time is logged by three demo technicians (Employees) with past dates, so job costs are real.
"""

import json
import math
from datetime import datetime, time, timedelta

import frappe
from frappe.utils import add_days, cint, flt, getdate, nowdate

from cascade_integration.api import billing, change_order
from cascade_integration.api.job import create_job_tasks
from cascade_integration.api.locations import create_tree
from cascade_integration.api.packages import expand_into
from cascade_integration.demo import billing as billing_demo
from cascade_integration.demo import load

TECHS = {
	"Technician": ("Alex", "Rivera (Demo)"),
	"Lead Technician": ("Sam", "Lee (Demo)"),
	"Programmer": ("Jordan", "Park (Demo)"),
	"Licensed Electrician": ("Sam", "Lee (Demo)"),
	"Project Manager": ("Casey", "Morgan (Demo)"),
}


def run(commit: bool = True) -> dict:
	load.run(make_quote=False, commit=False)
	company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
	_activity_costs()
	jobs = json.loads((load.DATA / "demo_jobs.json").read_text())
	out = {}
	for job in jobs:
		if frappe.db.exists("Customer", job["customer"]):
			print(f"{job['customer']} already exists, skipped")
			continue
		out[job["key"]] = BUILDERS[job["stage"]](job, company)
		print(f"{job['customer']}: {out[job['key']]}")
	if not frappe.db.exists("Customer", "Henderson Residence (Demo)"):
		out["henderson"] = _henderson(company)
		print(f"Henderson Residence (Demo): {out['henderson']}")
	if commit:
		frappe.db.commit()
	return out


# ---------------------------------------------------------------------------
# Building blocks


def _activity_costs():
	for phase in frappe.get_all("CI Phase", fields=["name", "cost_per_hour", "labor_item"]):
		if not frappe.db.exists("Activity Type", phase.name):
			frappe.get_doc({"doctype": "Activity Type", "activity_type": phase.name}).insert(
				ignore_permissions=True
			)
		rate = flt(
			frappe.db.get_value(
				"Item Price",
				{"item_code": phase.labor_item, "price_list": "Standard Selling"},
				"price_list_rate",
			)
		)
		frappe.db.set_value(
			"Activity Type", phase.name, {"costing_rate": flt(phase.cost_per_hour), "billing_rate": rate}
		)


def _employee(skill: str, company: str) -> str:
	first, last = TECHS.get(skill) or TECHS["Technician"]
	name = frappe.db.get_value("Employee", {"first_name": first, "last_name": last})
	if name:
		return name
	gender = frappe.db.get_value("Gender", "Prefer not to say") or frappe.db.get_value("Gender", {}, "name")
	return (
		frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": first,
				"last_name": last,
				"gender": gender,
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
				"company": company,
				"status": "Active",
				"designation": None,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _quote(job: dict, company: str, date) -> str:
	customer = load._customer(job["customer"])
	if job.get("customer_type") == "Company":
		frappe.db.set_value("Customer", customer, "customer_type", "Company")
	address = load._demo_address(customer, job.get("address"))
	load._demo_contact(customer, job.get("contact"))
	site = create_tree(job["site"], customer, job["tree"], address=address)
	rooms = _rooms(customer)
	quote = frappe.get_doc(
		{
			"doctype": "Quotation",
			"quotation_to": "Customer",
			"party_name": customer,
			"company": company,
			"transaction_date": date,
			"valid_till": add_days(nowdate(), 30),
			"order_type": "Sales",
			"selling_price_list": "Standard Selling",
			"currency": load._currency(),
			"ci_site": site,
		}
	)
	for add in job["adds"]:
		expand_into(
			quote,
			add["package"],
			rooms[add["room"]],
			units=add.get("units", 1),
			zones=add.get("zones", 1),
			run_length_ft=add.get("run_length_ft"),
		)
	quote.insert(ignore_permissions=True)
	return quote.name


def _rooms(customer: str) -> dict:
	return {
		r.location_name: r.name
		for r in frappe.get_all(
			"CI Location",
			filters={"customer": customer, "location_type": "Room"},
			fields=["name", "location_name"],
		)
	}


def _win(quotation: str, date) -> dict:
	from erpnext.selling.doctype.quotation.quotation import make_sales_order

	quote = frappe.get_doc("Quotation", quotation)
	quote.submit()
	so = make_sales_order(quote.name)
	so.transaction_date = date
	so.delivery_date = add_days(date, 60)
	for row in so.items:
		row.delivery_date = so.delivery_date
	so.insert()
	so.submit()
	result = create_job_tasks(so.name)
	result["sales_order"] = so.name
	return result


def _change(so_name: str, spec: dict, customer: str, approve: bool = True) -> str:
	rooms = _rooms(customer)
	co = frappe.get_doc(
		{
			"doctype": "CI Change Order",
			"sales_order": so_name,
			"title": spec["title"],
			"reason": spec["reason"],
			"date": add_days(nowdate(), -cint(spec.get("days_ago"))),
			"description": f"<p>{spec.get('description') or spec['title']}</p>",
		}
	)
	for item in spec.get("items") or []:
		co.append(
			"items",
			{
				"action": "Add",
				"item_code": item["item_code"],
				"qty": item["qty"],
				"line_type": item.get("line_type") or "Material",
				"system": item.get("system"),
				"phase": item.get("phase"),
				"location": rooms.get(item.get("room")),
			},
		)
	for task in spec.get("tasks") or []:
		co.append(
			"tasks",
			{**{k: v for k, v in task.items() if k != "room"}, "location": rooms.get(task.get("room"))},
		)
	co.insert()
	if spec.get("package"):
		change_order.add_package(
			co.name,
			spec["package"],
			rooms.get(spec.get("room")),
			units=spec.get("units", 1),
			zones=spec.get("zones", 1),
		)
	change_order.set_status(co.name, "Sent")
	if approve:
		contact = frappe.db.get_value("Customer", customer, "customer_primary_contact")
		who = frappe.db.get_value("Contact", contact, "full_name") if contact else customer
		change_order.approve(co.name, who, approved_on=co.date)
	return co.name


_CLOCK: dict[tuple, datetime] = {}


def _next_slot(employee: str, day) -> datetime:
	"""The next free time for this technician on this day (timesheets may not overlap)."""
	key = (employee, str(getdate(day)))
	if key not in _CLOCK:
		last = frappe.db.sql(
			"""select max(d.to_time) from `tabTimesheet Detail` d join `tabTimesheet` t on t.name = d.parent
			where t.employee = %s and date(d.from_time) = %s and t.docstatus < 2""",
			(employee, key[1]),
		)[0][0]
		_CLOCK[key] = last or datetime.combine(getdate(day), time(8, 0))
	return _CLOCK[key]


def _do_work(project: str, progress: dict, start, company: str, end=None):
	"""Complete a share of each phase's tasks, logging their time on past dates."""
	end = getdate(end or nowdate())
	tasks = frappe.get_all(
		"Task",
		filters={"project": project, "status": ("!=", "Cancelled")},
		fields=["name", "ci_phase", "ci_skill", "expected_time", "ci_location"],
		order_by="creation asc",
	)
	order = {p.name: cint(p.sort_order) for p in frappe.get_all("CI Phase", fields=["name", "sort_order"])}
	tasks.sort(key=lambda t: (order.get(t.ci_phase, 999), t.ci_location or ""))
	by_phase: dict[str, list] = {}
	for t in tasks:
		by_phase.setdefault(t.ci_phase, []).append(t)
	done = []
	for phase, rows in by_phase.items():
		share = progress.get(phase, progress.get("*", 0))
		done += rows[: math.floor(len(rows) * share + 1e-9)]
	if not done:
		return 0
	# Spread the work evenly from start to end, a few tasks a day per tech.
	span = max((end - getdate(start)).days, 1)
	for i, t in enumerate(done):
		day = add_days(start, int(span * i / len(done)))
		employee = _employee(t.ci_skill or "Technician", company)
		begin = _next_slot(employee, day)
		# Real jobs drift: some tasks run over, some under.
		hours = flt(flt(t.expected_time) * (0.9, 1.0, 1.15, 1.3)[i % 4], 2) or 0.25
		ts = frappe.get_doc(
			{
				"doctype": "Timesheet",
				"company": company,
				"employee": employee,
				"parent_project": project,
				"time_logs": [
					{
						"activity_type": t.ci_phase
						if frappe.db.exists("Activity Type", t.ci_phase)
						else None,
						"from_time": begin,
						"hours": hours,
						"to_time": begin + timedelta(hours=hours),
						"project": project,
						"task": t.name,
						"costing_rate": flt(frappe.db.get_value("Activity Type", t.ci_phase, "costing_rate")),
						"description": f"Demo time on {t.name}",
					}
				],
			}
		)
		ts.insert(ignore_permissions=True)
		ts.submit()
		_CLOCK[(employee, str(getdate(day)))] = begin + timedelta(hours=hours + 0.25)
		frappe.db.set_value(
			"Task",
			t.name,
			{"status": "Completed", "progress": 100, "completed_on": getdate(day)},
			update_modified=False,
		)
	doc = frappe.get_doc("Project", project)
	doc.update_percent_complete()
	doc.db_update()
	return len(done)


def _stock_and_deliver(so_name: str, share: float, date):
	"""Receive the order's equipment into stock, then deliver ``share`` of it."""
	from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

	so = frappe.get_doc("Sales Order", so_name)
	stock = [r for r in so.items if frappe.db.get_value("Item", r.item_code, "is_stock_item")]
	if not stock:
		return None
	receipt = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Receipt",
			"company": so.company,
			"posting_date": add_days(date, -1),
			"set_posting_time": 1,
			"items": [
				{
					"item_code": r.item_code,
					"qty": r.stock_qty,
					"uom": r.stock_uom,
					"conversion_factor": 1,
					"t_warehouse": r.warehouse,
					"basic_rate": flt(r.get("ci_unit_cost")) or 1,
				}
				for r in stock
			],
		}
	)
	receipt.insert(ignore_permissions=True)
	receipt.submit()

	dn = make_delivery_note(so.name)
	keep = []
	for row in dn.items:
		if not frappe.db.get_value("Item", row.item_code, "is_stock_item"):
			continue
		whole = frappe.db.get_value("UOM", row.uom, "must_be_whole_number")
		qty = flt(row.qty) * share
		row.qty = math.floor(qty) if whole else flt(qty, 2)
		if row.qty > 0:
			keep.append(row)
	if not keep:
		return None
	dn.set("items", keep)
	dn.posting_date = date
	dn.set_posting_time = 1
	dn.insert(ignore_permissions=True)
	dn.submit()
	return dn.name


def _pay(invoice: str, date):
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	if not invoice or not flt(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount")):
		return None
	pe = get_payment_entry("Sales Invoice", invoice)
	pe.posting_date = date
	pe.reference_no = f"DEMO-{invoice}"
	pe.reference_date = date
	pe.insert(ignore_permissions=True)
	pe.submit()
	return pe.name


def _applications(so_name: str, specs: list, retainage_pct: float) -> list:
	names = []
	suggested = billing.progress_by_line(so_name)
	for spec in specs:
		date = add_days(nowdate(), -cint(spec["days_ago"]))
		app = frappe.get_doc(
			{
				"doctype": "CI Pay Application",
				"sales_order": so_name,
				"application_date": date,
				"period_to": add_days(date, -1),
				"retainage_pct": retainage_pct,
				"release_retainage": cint(spec.get("release")),
			}
		).insert()
		for row in app.lines:
			if flt(row.scheduled_value) < 0 or spec.get("release"):
				target = 100.0  # deductive change orders, and the final application
			else:
				target = min(flt(suggested.get(row.line_key)) * flt(spec["scale"]), 100.0)
			line = {f: row.get(f) for f in ("scheduled_value", "from_previous", "materials_stored")}
			billing.billing_math.set_percent(line, target)
			if flt(row.scheduled_value) < 0 or flt(line["this_period"]) > 0:
				row.this_period = line["this_period"]
		app.save()
		app.submit()
		if spec.get("paid"):
			# Pay every invoice on the job that is open as of this application.
			for si in frappe.get_all(
				"Sales Invoice",
				filters={
					"ci_pay_application": ("is", "set"),
					"project": app.project,
					"docstatus": 1,
					"outstanding_amount": (">", 0),
				},
				pluck="name",
			):
				_pay(
					si, add_days(date, 12) if getdate(add_days(date, 12)) <= getdate(nowdate()) else nowdate()
				)
		names.append(app.name)
	return names


# ---------------------------------------------------------------------------
# One builder per stage


def _stage_quote(job, company):
	return {"quotation": _quote(job, company, add_days(nowdate(), -3))}


def _stage_won(job, company):
	start = add_days(nowdate(), -cint(job.get("start_days_ago")))
	quote = _quote(job, company, add_days(start, -14))
	result = _win(quote, start)
	co = _change(result["sales_order"], job["pending_change"], job["customer"], approve=False)
	return {"quotation": quote, **result, "pending_change_order": co}


def _stage_billing(job, company, close=False):
	start = add_days(nowdate(), -cint(job.get("start_days_ago")))
	quote = _quote(job, company, add_days(start, -21))
	result = _win(quote, start)
	so, project = result["sales_order"], result["project"]
	changes = [_change(so, spec, job["customer"]) for spec in job.get("changes") or []]
	end = add_days(nowdate(), -12) if close else nowdate()
	worked = _do_work(project, job.get("progress") or {}, add_days(start, 3), company, end)
	delivery = _stock_and_deliver(so, flt(job.get("delivered")), add_days(start, 10))
	apps = _applications(so, job.get("applications") or [], flt(job.get("retainage_pct")) or 10)
	if close:
		frappe.db.set_value("Project", project, {"status": "Completed", "percent_complete": 100})
	return {
		"quotation": quote,
		**result,
		"change_orders": changes,
		"tasks_done": worked,
		"delivery": delivery,
		"applications": apps,
	}


def _stage_complete(job, company):
	return _stage_billing(job, company, close=True)


def _henderson(company):
	quote = load._demo_job(company)
	result = load.win_quote(quote, commit=False)
	# Log time on the work the demo marked done (pre-wire, and some trim), then bill it.
	for t in frappe.get_all(
		"Task", filters={"project": result["project"], "status": "Completed"}, pluck="name"
	):
		frappe.db.set_value("Task", t, "status", "Open", update_modified=False)
	_do_work(result["project"], {"Pre-wire": 0.85, "Trim": 0.15}, add_days(nowdate(), -12), company)
	billing_demo.run(result["sales_order"], commit=False)
	# Delivered after the change orders, which remove an access point that must not be delivered yet.
	_stock_and_deliver(result["sales_order"], 0.3, nowdate())
	return result


BUILDERS = {
	"quote": _stage_quote,
	"won": _stage_won,
	"billing": _stage_billing,
	"complete": _stage_complete,
}
