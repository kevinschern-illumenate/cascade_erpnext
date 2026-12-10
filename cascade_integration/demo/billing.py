# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Demo change orders and pay applications on the won demo job.

    bench --site <site> execute cascade_integration.demo.billing.run

Needs the job from ``cascade_integration.demo.load.win_quote``. It makes three change orders
(an added package the client asked for, a deductive change, and an internal-error fix at no
charge), approves them, and makes pay application 1 from job progress, with materials stored.
"""

import frappe
from frappe.utils import add_days, flt, nowdate

from cascade_integration.api import billing, change_order


def _demo_order() -> str:
	name = frappe.db.get_value(
		"Sales Order",
		{"docstatus": 1, "customer_name": ("like", "%(Demo)%")},
		"name",
		order_by="creation desc",
	)
	if not name:
		frappe.throw("Run cascade_integration.demo.load.win_quote first.")
	return name


def _room(so, label):
	for row in so.items:
		loc = row.get("ci_location")
		if loc and label.lower() in (loc or "").lower():
			return loc
	return None


def run(sales_order: str | None = None, commit=True):
	so_name = sales_order or _demo_order()
	so = frappe.get_doc("Sales Order", so_name)
	if frappe.db.exists("CI Change Order", {"sales_order": so_name}):
		print("Demo change orders already exist for", so_name)
		return

	# 1. Client asks for a camera and speakers on the back patio.
	co1 = frappe.get_doc(
		{
			"doctype": "CI Change Order",
			"sales_order": so_name,
			"title": "Add patio speakers and a second patio camera",
			"reason": "Client Request",
			"description": "<p>Client asked for outdoor audio on the back patio and a second camera covering the side yard.</p>",
			"schedule_days": 2,
		}
	).insert()
	patio = _room(so, "Patio")
	change_order.add_package(co1.name, "Ceiling Speaker Pair", patio)
	change_order.add_package(co1.name, "Surveillance Camera", patio)
	change_order.set_status(co1.name, "Sent")
	change_order.approve(co1.name, "Pat Henderson (Demo)")

	# 2. Deductive: the client drops one wireless access point.
	so.reload()
	ap = next(
		(r.ci_package_instance for r in so.items if r.get("ci_package") == "Wireless Access Point"), None
	)
	if ap:
		co2 = frappe.get_doc(
			{
				"doctype": "CI Change Order",
				"sales_order": so_name,
				"title": "Delete one wireless access point",
				"reason": "Client Request",
				"description": "<p>Client will use the existing mesh unit in this area.</p>",
			}
		).insert()
		change_order.remove_package(co2.name, ap)
		change_order.approve(co2.name, "Pat Henderson (Demo)")

	# 3. Internal error: we under-counted cable; no charge to the client, cost stays on the job.
	co3 = frappe.get_doc(
		{
			"doctype": "CI Change Order",
			"sales_order": so_name,
			"title": "Extra Cat6 missed in takeoff",
			"reason": "Internal Error",
			"description": "<p>Takeoff missed the run to the detached garage.</p>",
		}
	)
	cable = next((r for r in so.items if r.item_code == "DEMO-CAT6"), None)
	if cable:
		co3.append(
			"items",
			{
				"action": "Add",
				"item_code": cable.item_code,
				"qty": 250,
				"line_type": "Material",
				"system": cable.get("ci_system") or "Infrastructure",
				"phase": "Pre-wire",
			},
		)
	co3.append(
		"tasks",
		{"task": "Pull Cat6 to detached garage", "phase": "Pre-wire", "hours": 2, "skill": "Technician"},
	)
	co3.insert()
	change_order.approve(co3.name, "Office (internal)")

	# Pay application 1: fill from progress, plus equipment stored on site.
	app = frappe.get_doc(
		{
			"doctype": "CI Pay Application",
			"sales_order": so_name,
			"application_date": nowdate(),
			"period_to": add_days(nowdate(), -1),
			"retainage_pct": 10,
		}
	).insert()
	billing.fill_from_progress(app.name)
	app.reload()
	for row in app.lines:
		if "Network - Equipment" in row.description or "Audio - Equipment" in row.description:
			row.materials_stored = flt(row.scheduled_value * 0.4, 0)
	app.save()
	app.submit()
	# Pay application 2 is left as a draft to show carry-forward.
	app2 = frappe.get_doc(
		{
			"doctype": "CI Pay Application",
			"sales_order": so_name,
			"application_date": nowdate(),
			"period_to": nowdate(),
		}
	).insert()
	print("Change orders and pay applications:", co1.name, co3.name, app.name, app2.name)
	if commit:
		frappe.db.commit()
	return {
		"sales_order": so_name,
		"change_orders": [co1.name, co3.name],
		"applications": [app.name, app2.name],
	}
