# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""APIs for the technician web app at /tech.

Everything goes through ``frappe.get_list`` / ``get_doc(...).check_permission`` so a
technician sees only what their roles allow (Projects User covers Project, Task and
Timesheet). Prices are never returned: the field needs items, rooms, tasks and hours.
"""

import html
from collections import OrderedDict
from datetime import timedelta
from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, now_datetime, nowdate, strip_html
from frappe.utils.html_utils import sanitize_html

STATUSES = ("Open", "Working", "Pending Review", "Completed")
TASK_FIELDS = [
	"name",
	"subject",
	"status",
	"expected_time",
	"actual_time",
	"ci_phase",
	"ci_location",
	"ci_skill",
	"ci_item",
	"ci_package",
	"ci_quantity",
	"project",
	"progress",
	"_assign",
	"modified",
]


def _assigned(task) -> list[str]:
	try:
		return frappe.parse_json(task.get("_assign") or "[]") or []
	except Exception:
		return []


def _phase_order() -> dict[str, int]:
	return {p.name: cint(p.sort_order) for p in frappe.get_all("CI Phase", fields=["name", "sort_order"])}


def _room(location: str | None) -> str | None:
	if not location:
		return None
	return frappe.get_cached_value("CI Location", location, "location_name") or location


def _task_out(t) -> dict:
	return {
		"name": t.name,
		"subject": t.subject,
		"status": t.status,
		"hours": flt(t.expected_time, 2),
		"actual": flt(t.actual_time, 2),
		"phase": t.ci_phase,
		"room": _room(t.ci_location),
		"location": t.ci_location,
		"skill": t.ci_skill,
		"item": t.ci_item,
		"package": t.ci_package,
		"quantity": t.ci_quantity,
		"project": t.project,
		"assigned": _assigned(t),
		"mine": frappe.session.user in _assigned(t),
	}


def _hours(rows) -> dict:
	est = sum(flt(r.expected_time) for r in rows)
	done = sum(flt(r.expected_time) for r in rows if r.status == "Completed")
	return {
		"estimated": flt(est, 2),
		"actual": flt(sum(flt(r.actual_time) for r in rows), 2),
		"done": flt(done, 2),
		"percent": flt(done / est * 100, 0) if est else 0,
		"tasks": len(rows),
		"open": len([r for r in rows if r.status != "Completed"]),
	}


@frappe.whitelist()
def home() -> dict:
	"""Active jobs with progress, and the tasks assigned to the current user."""
	projects = frappe.get_list(
		"Project",
		filters={"status": "Open"},
		fields=["name", "project_name", "customer", "ci_site", "percent_complete", "expected_end_date"],
		order_by="modified desc",
		limit_page_length=50,
	)
	names = [p.name for p in projects]
	tasks = (
		frappe.get_list(
			"Task",
			filters={"project": ["in", names], "status": ["!=", "Cancelled"]},
			fields=TASK_FIELDS,
			limit_page_length=0,
		)
		if names
		else []
	)
	by_project: dict[str, list] = {}
	for t in tasks:
		by_project.setdefault(t.project, []).append(t)
	order = _phase_order()
	jobs = []
	for p in projects:
		rows = by_project.get(p.name, [])
		open_phases = sorted(
			{r.ci_phase for r in rows if r.status != "Completed" and r.ci_phase},
			key=lambda x: order.get(x, 999),
		)
		jobs.append(
			{
				"name": p.name,
				"title": p.project_name,
				"customer": p.customer,
				"site": p.ci_site,
				"end": p.expected_end_date,
				"current_phase": open_phases[0] if open_phases else None,
				"mine": len(
					[r for r in rows if frappe.session.user in _assigned(r) and r.status != "Completed"]
				),
				**_hours(rows),
			}
		)
	mine = [
		_task_out(t)
		for t in sorted(tasks, key=lambda t: (order.get(t.ci_phase, 999), t.project or ""))
		if frappe.session.user in _assigned(t) and t.status != "Completed"
	]
	return {
		"user": frappe.session.user,
		"full_name": frappe.utils.get_fullname(),
		"jobs": jobs,
		"my_tasks": mine,
	}


def _site_details(site: str | None, customer: str | None) -> dict:
	out = {"site": site, "address": None, "map_url": None, "contact": None, "phone": None}
	address = frappe.db.get_value("CI Location", site, "address") if site else None
	if not address and customer:
		address = frappe.db.get_value("Customer", customer, "customer_primary_address")
	if address and frappe.has_permission("Address", "read", address):
		a = frappe.db.get_value(
			"Address", address, ["address_line1", "address_line2", "city", "state", "pincode"], as_dict=True
		)
		if a:
			text = ", ".join(x for x in (a.address_line1, a.address_line2, a.city, a.state, a.pincode) if x)
			out["address"] = text
			out["map_url"] = "https://maps.google.com/?q=" + quote(text)
	if customer:
		contact = frappe.db.get_value("Customer", customer, "customer_primary_contact")
		if contact and frappe.has_permission("Contact", "read", contact):
			c = frappe.db.get_value("Contact", contact, ["full_name", "mobile_no", "phone"], as_dict=True)
			if c:
				out["contact"] = c.full_name
				out["phone"] = c.mobile_no or c.phone
	return out


@frappe.whitelist()
def project_dashboard(project: str) -> dict:
	"""One job: site, progress by phase, tasks by phase and room, and the equipment list by room."""
	doc = frappe.get_doc("Project", project)
	doc.check_permission("read")
	tasks = frappe.get_list(
		"Task",
		filters={"project": project, "status": ["!=", "Cancelled"]},
		fields=TASK_FIELDS,
		limit_page_length=0,
	)
	order = _phase_order()
	tasks.sort(key=lambda t: (order.get(t.ci_phase, 999), t.ci_location or "", t.subject))

	phases: OrderedDict = OrderedDict()
	for t in tasks:
		phases.setdefault(t.ci_phase or _("Other"), []).append(t)
	phase_rows = [
		{"phase": ph, **_hours(rows), "tasks_list": [_task_out(r) for r in rows]}
		for ph, rows in phases.items()
	]

	rooms: OrderedDict = OrderedDict()
	for t in tasks:
		rooms.setdefault(_room(t.ci_location) or _("No room"), []).append(t)
	room_rows = [{"room": room, **_hours(rows)} for room, rows in rooms.items()]

	equipment: OrderedDict = OrderedDict()
	if doc.sales_order and frappe.has_permission("Sales Order", "read", doc.sales_order):
		for row in frappe.get_all(
			"Sales Order Item",
			filters={"parent": doc.sales_order, "ci_line_type": ["!=", "Labor"]},
			fields=["item_code", "item_name", "qty", "uom", "ci_location", "ci_system", "ci_package"],
			order_by="idx",
		):
			room = _room(row.ci_location) or _("No room")
			equipment.setdefault(room, []).append(
				{
					"item_code": row.item_code,
					"item_name": row.item_name,
					"qty": flt(row.qty, 2),
					"uom": row.uom,
					"system": row.ci_system,
					"package": row.ci_package,
				}
			)

	return {
		"name": doc.name,
		"title": doc.project_name,
		"customer": doc.customer,
		"status": doc.status,
		"sales_order": doc.sales_order,
		"start": doc.expected_start_date,
		"end": doc.expected_end_date,
		"notes": strip_html(doc.notes or "") if doc.get("notes") else None,
		**_site_details(doc.get("ci_site"), doc.customer),
		"totals": _hours(tasks),
		"phases": phase_rows,
		"rooms": room_rows,
		"equipment": [{"room": k, "items": v} for k, v in equipment.items()],
	}


@frappe.whitelist()
def task_detail(task: str) -> dict:
	doc = frappe.get_doc("Task", task)
	doc.check_permission("read")
	t = _task_out(doc)
	t["description"] = sanitize_html(doc.description) if doc.description else None
	t["project_title"] = frappe.db.get_value("Project", doc.project, "project_name") if doc.project else None
	t["item_name"] = frappe.get_cached_value("Item", doc.ci_item, "item_name") if doc.get("ci_item") else None
	t["comments"] = [
		{
			"by": frappe.utils.get_fullname(c.owner),
			"when": c.creation,
			"text": html.unescape(strip_html(c.content or "")),
		}
		for c in frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Task", "reference_name": task, "comment_type": "Comment"},
			fields=["owner", "creation", "content"],
			order_by="creation desc",
			limit=50,
		)
	]
	t["photos"] = [
		f.file_url
		for f in frappe.get_all(
			"File",
			filters={"attached_to_doctype": "Task", "attached_to_name": task},
			fields=["file_url"],
			order_by="creation desc",
		)
		if (f.file_url or "")
		.lower()
		.split("?")[0]
		.endswith((".jpg", ".jpeg", ".png", ".webp", ".heic", ".gif"))
	]
	t["time_logs"] = [
		{
			"hours": flt(r.hours, 2),
			"from": r.from_time,
			"by": frappe.utils.get_fullname(r.owner),
			"note": r.description,
		}
		for r in frappe.get_all(
			"Timesheet Detail",
			filters={"task": task, "docstatus": 1},
			fields=["hours", "from_time", "owner", "description"],
			order_by="from_time desc",
			limit=50,
		)
	]
	return t


@frappe.whitelist(methods=["POST"])
def set_status(task: str, status: str) -> dict:
	if status not in STATUSES:
		frappe.throw(_("Unknown status {0}").format(status))
	doc = frappe.get_doc("Task", task)
	doc.check_permission("write")
	doc.status = status
	if status == "Completed":
		doc.progress = 100
		doc.completed_by = frappe.session.user
		doc.completed_on = nowdate()
	if status == "Working" and not doc.act_start_date:
		doc.act_start_date = nowdate()
	doc.save()
	return _task_out(doc)


@frappe.whitelist(methods=["POST"])
def assign_to_me(task: str) -> dict:
	from frappe.desk.form.assign_to import add

	doc = frappe.get_doc("Task", task)
	doc.check_permission("write")
	if frappe.session.user not in _assigned(doc):
		add({"doctype": "Task", "name": task, "assign_to": [frappe.session.user]})
	doc.reload()
	return _task_out(doc)


@frappe.whitelist(methods=["POST"])
def add_note(task: str, text: str) -> dict:
	doc = frappe.get_doc("Task", task)
	doc.check_permission("read")
	text = (text or "").strip()
	if not text:
		frappe.throw(_("Write a note first."))
	doc.add_comment("Comment", frappe.utils.escape_html(text))
	return {"ok": True}


@frappe.whitelist(methods=["POST"])
def log_time(task: str, hours, note: str | None = None) -> dict:
	"""Book hours against the task on a submitted Timesheet, so Task and Project actual time update."""
	hours = flt(hours)
	if hours <= 0 or hours > 24:
		frappe.throw(_("Enter between 0 and 24 hours."))
	task_doc = frappe.get_doc("Task", task)
	task_doc.check_permission("read")
	employee = frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "name")
	activity = (
		task_doc.get("ci_phase") if frappe.db.exists("Activity Type", task_doc.get("ci_phase")) else None
	)
	# Logs are booked as ending now. A tech logging several tasks back to back would overlap
	# their own earlier entries (ERPNext refuses overlaps), so stack after the latest one.
	start = now_datetime() - timedelta(hours=hours)
	if employee:
		condition, value = "t.employee = %s", employee
	else:
		condition, value = "ifnull(t.employee, '') = '' and t.owner = %s", frappe.session.user
	last_end = frappe.db.sql(
		f"""select max(d.to_time) from `tabTimesheet Detail` d join `tabTimesheet` t on t.name = d.parent
		where {condition} and t.docstatus < 2""",
		value,
	)[0][0]
	if last_end and get_datetime(last_end) > start:
		start = get_datetime(last_end)
	end = start + timedelta(hours=hours)
	ts = frappe.get_doc(
		{
			"doctype": "Timesheet",
			"employee": employee,
			"company": task_doc.company or frappe.db.get_value("Project", task_doc.project, "company"),
			"parent_project": task_doc.project,
			"note": note,
			"time_logs": [
				{
					"activity_type": activity,
					"from_time": start,
					"to_time": end,
					"hours": hours,
					"project": task_doc.project,
					"task": task,
					"description": note or task_doc.subject,
				}
			],
		}
	)
	ts.insert()
	ts.submit()
	if task_doc.status == "Open":
		frappe.db.set_value("Task", task, "status", "Working")
	return {"timesheet": ts.name, "hours": hours}
