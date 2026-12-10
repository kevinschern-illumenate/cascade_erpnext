# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Job tasks: from the quote to the Sales Order to a Project with Tasks and a task board.

The quote's Job Tasks tab lists every task the packages and items need, with estimated
hours, room, phase and skill (see ``package_engine``). When the Sales Order is made from
the quote, the tasks of the packages it kept come along. "Create Job Tasks" on the
submitted order makes a Project, one Task per row and a Kanban board (Open, Working,
Pending Review, Completed) filtered to the project, which is the Trello-style view for
the technicians.
"""

import frappe
from frappe import _
from frappe.utils import flt

BOARD_COLUMNS = ("Open", "Working", "Pending Review", "Completed")
CARD_FIELDS = ("ci_phase", "ci_location", "expected_time", "ci_skill")
TASK_FIELDS = (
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


def copy_tasks_from_quotation(doc, method=None):
	"""Sales Order ``before_insert``: bring the job tasks over from its quotations."""
	if doc.get("ci_tasks"):
		return
	quotations = []
	for row in doc.items:
		if row.get("prevdoc_docname") and row.prevdoc_docname not in quotations:
			quotations.append(row.prevdoc_docname)
	if not quotations:
		return
	kept = {row.ci_package_instance for row in doc.items if row.get("ci_package_instance")}
	for name in quotations:
		quote = frappe.get_doc("Quotation", name)
		if not doc.get("ci_site") and quote.get("ci_site"):
			doc.ci_site = quote.ci_site
		for task in quote.get("ci_tasks") or []:
			# Tasks of a package the client dropped stay behind; tasks added by hand come along.
			if task.package_instance and task.package_instance not in kept:
				continue
			doc.append("ci_tasks", {f: task.get(f) for f in TASK_FIELDS})


def _location_label(location):
	if not location:
		return None
	return frappe.db.get_value("CI Location", location, "location_name") or location


@frappe.whitelist(methods=["POST"])
def create_job_tasks(sales_order: str) -> dict:
	"""Make (or top up) the Project, its Tasks and its task board from a submitted order."""
	so = frappe.get_doc("Sales Order", sales_order)
	so.check_permission("write")
	if so.docstatus != 1:
		frappe.throw(_("Submit the Sales Order first."))
	if not so.get("ci_tasks"):
		frappe.throw(
			_("This order has no job tasks. Add packages on the quotation, or add rows on the Job Tasks tab.")
		)

	project = so.project if so.project and frappe.db.exists("Project", so.project) else None
	if not project:
		project_doc = frappe.get_doc(
			{
				"doctype": "Project",
				"project_name": f"{so.customer_name or so.customer} - {so.name}",
				"customer": so.customer,
				"sales_order": so.name,
				"company": so.company,
				"expected_start_date": so.transaction_date,
				"expected_end_date": so.delivery_date,
				"ci_site": so.get("ci_site"),
				"percent_complete_method": "Task Weight",
			}
		).insert()
		project = project_doc.name
		frappe.db.set_value("Sales Order", so.name, "project", project)

	created = 0
	for row in so.ci_tasks:
		if row.task_link and frappe.db.exists("Task", row.task_link):
			continue
		room = _location_label(row.location)
		task = frappe.get_doc(
			{
				"doctype": "Task",
				"subject": f"{row.task} ({room})" if room else row.task,
				"project": project,
				"status": "Open",
				"expected_time": flt(row.hours),
				"task_weight": flt(row.hours) or 1,
				"description": (row.notes or "").replace("\n", "<br>") or None,
				"company": so.company,
				"ci_location": row.location,
				"ci_phase": row.phase,
				"ci_skill": row.skill,
				"ci_package": row.package,
				"ci_item": row.item_code,
				"ci_quantity": row.quantity,
			}
		).insert()
		frappe.db.set_value("CI Job Task", row.name, "task_link", task.name)
		created += 1

	board = ensure_board(project)
	return {"project": project, "created": created, "board": board}


def ensure_board(project: str) -> str:
	"""A Kanban board of the project's Tasks by status (Trello-style lists)."""
	name = f"{project} Tasks"[:140]
	if frappe.db.exists("Kanban Board", name):
		return name
	board = frappe.new_doc("Kanban Board")
	board.kanban_board_name = name
	board.reference_doctype = "Task"
	board.field_name = "status"
	board.filters = frappe.as_json([["Task", "project", "=", project]])
	board.show_labels = 1
	board.fields = frappe.as_json(list(CARD_FIELDS))
	meta = frappe.get_meta("Task")
	for fieldname in CARD_FIELDS:
		board.append("card_fields", {"fieldname": fieldname, "label": meta.get_label(fieldname)})
	for fieldname in ("ci_phase", "ci_location", "ci_skill"):
		board.append("group_by_fields", {"fieldname": fieldname, "label": meta.get_label(fieldname)})
	for column in BOARD_COLUMNS:
		board.append("columns", {"column_name": column, "status": "Active"})
	board.insert(ignore_permissions=True)
	return board.name


@frappe.whitelist()
def task_summary(doctype: str, name: str) -> dict:
	"""Hours by phase and by skill from a quote's or order's Job Tasks tab."""
	if doctype not in ("Quotation", "Sales Order"):
		frappe.throw(_("Not supported"))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	by_phase, by_skill, by_room = {}, {}, {}
	for row in doc.get("ci_tasks") or []:
		hours = flt(row.hours)
		by_phase[row.phase or _("(No phase)")] = by_phase.get(row.phase or _("(No phase)"), 0) + hours
		by_skill[row.skill or _("(Any)")] = by_skill.get(row.skill or _("(Any)"), 0) + hours
		room = _location_label(row.location) or _("(No location)")
		by_room[room] = by_room.get(room, 0) + hours

	def r(d):
		return [{"key": k, "hours": flt(v, 2)} for k, v in d.items()]

	return {
		"tasks": len(doc.get("ci_tasks") or []),
		"hours": flt(sum(by_phase.values()), 2),
		"phase": r(by_phase),
		"skill": r(by_skill),
		"room": r(by_room),
	}
