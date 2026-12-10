# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Load placeholder demo data: items, prices, packages, one job with a location tree and a quote.

    bench --site <site> execute cascade_integration.demo.load.run

Run it after the ERPNext setup wizard (it needs a company and the standard price lists).
It is safe to run twice: existing records are kept, and a second run makes a new quote.

Every record here is a placeholder shaped like the iPoint export will be (item code,
manufacturer, model, system, unit, sell, cost, labor hours by phase; packages as
components plus labor). Items carry ``ci_source_system = "Sample"`` so they are easy to
find and remove once the real catalog is imported.
"""

import json
from pathlib import Path

import frappe
from frappe.utils import nowdate

from cascade_integration.api.locations import create_tree
from cascade_integration.api.packages import expand_into
from cascade_integration.install import PHASES, seed_masters

DATA = Path(__file__).parent / "sample_data"
SOURCE = "Sample"
ITEM_GROUPS = ("Cascade Equipment", "Cascade Wire and Parts", "Cascade Labor")
UOMS = {"Foot": 0, "Hour": 0, "Pair": 1, "Nos": 1}


def _json(name):
	return json.loads((DATA / name).read_text())


def run(make_quote: bool = True, commit: bool = True):
	company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
	if not company:
		frappe.throw("Finish the ERPNext setup wizard first (no Company found).")
	seed_masters()
	_masters()
	_items()
	_phase_labor()
	_packages()
	quotation = _demo_job(company) if make_quote else None
	if commit:
		frappe.db.commit()
	print(f"Demo data loaded. Quotation: {quotation}")
	return quotation


def _ensure(doctype, name, values):
	if not frappe.db.exists(doctype, name):
		frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)


def _masters():
	for uom, whole in UOMS.items():
		_ensure("UOM", uom, {"uom_name": uom, "must_be_whole_number": whole})
	root = frappe.db.get_value("Item Group", {"is_group": 1, "parent_item_group": ["in", ("", None)]}, "name")
	for group in ITEM_GROUPS:
		_ensure("Item Group", group, {"item_group_name": group, "parent_item_group": root, "is_group": 0})
	_ensure("Brand", "Sample Brand", {"brand": "Sample Brand"})
	_ensure(
		"Price List",
		"Standard Selling",
		{"price_list_name": "Standard Selling", "selling": 1, "currency": _currency()},
	)
	_ensure(
		"Price List",
		"Standard Buying",
		{"price_list_name": "Standard Buying", "buying": 1, "currency": _currency()},
	)


def _currency():
	company = frappe.defaults.get_global_default("company")
	return frappe.db.get_value("Company", company, "default_currency") or "USD"


def _price(item_code, price_list, rate):
	if not rate or frappe.db.exists("Item Price", {"item_code": item_code, "price_list": price_list}):
		return
	frappe.get_doc(
		{"doctype": "Item Price", "item_code": item_code, "price_list": price_list, "price_list_rate": rate}
	).insert(ignore_permissions=True)


def _items():
	for row in _json("items.json"):
		code = row["item_code"]
		if not frappe.db.exists("Item", code):
			doc = frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_name": row["item_name"],
					"description": row.get("notes_text") or row["item_name"],
					"item_group": row["item_group"],
					"stock_uom": row["uom"],
					"is_stock_item": row["is_stock_item"],
					"include_item_in_manufacturing": 0,
					"brand": row.get("brand"),
					"valuation_rate": row["cost_rate"],
					"ci_model_number": row.get("model_number"),
					"ci_system": row.get("system"),
					"ci_rack_units": row.get("rack_units"),
					"ci_watts": row.get("watts"),
					"ci_btu_h": row.get("btu_h"),
					"ci_poe_watts": row.get("poe_watts"),
					"ci_weight_lbs": row.get("weight_lbs"),
					"ci_source_system": SOURCE,
					"ci_source_id": code,
					"ci_default_labor": row["default_labor"],
				}
			)
			doc.insert(ignore_permissions=True)
		_price(code, "Standard Selling", row["sell_rate"])
		_price(code, "Standard Buying", row["cost_rate"])


def _phase_labor():
	costs = {r["item_code"]: r["cost_rate"] for r in _json("items.json")}
	for phase, item_code, _licensed in PHASES:
		doc = frappe.get_doc("CI Phase", phase)
		if not doc.labor_item and frappe.db.exists("Item", item_code):
			doc.labor_item = item_code
		if not doc.cost_per_hour:
			doc.cost_per_hour = costs.get(item_code, 0)
		doc.save(ignore_permissions=True)


def _packages():
	rows = _json("packages.json")
	# Nested packages last, so the packages they include exist first.
	rows.sort(key=lambda r: any(c["component_type"] == "Package" for c in r["components"]))
	for row in rows:
		if frappe.db.exists("CI Package", row["package_name"]):
			continue
		frappe.get_doc({"doctype": "CI Package", **{k: v for k, v in row.items() if v is not None}}).insert(
			ignore_permissions=True
		)


def _customer(name):
	if frappe.db.exists("Customer", name):
		return name
	group = frappe.db.get_single_value("Selling Settings", "customer_group") or frappe.db.get_value(
		"Customer Group", {"is_group": 0}, "name"
	)
	territory = frappe.db.get_single_value("Selling Settings", "territory") or frappe.db.get_value(
		"Territory", {"is_group": 0}, "name"
	)
	return (
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": name,
				"customer_type": "Individual",
				"customer_group": group,
				"territory": territory,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _demo_address(customer, data):
	if not data:
		return None
	existing = frappe.db.get_value(
		"Dynamic Link", {"link_doctype": "Customer", "link_name": customer, "parenttype": "Address"}, "parent"
	)
	if existing:
		return existing
	address = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": customer,
			"address_type": "Shipping",
			"is_primary_address": 1,
			"is_shipping_address": 1,
			**data,
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	).insert(ignore_permissions=True)
	frappe.db.set_value("Customer", customer, "customer_primary_address", address.name)
	return address.name


def _demo_contact(customer, data):
	if not data or frappe.db.get_value("Customer", customer, "customer_primary_contact"):
		return
	contact = frappe.get_doc(
		{
			"doctype": "Contact",
			"first_name": data["first_name"],
			"last_name": data.get("last_name"),
			"is_primary_contact": 1,
			"phone_nos": [{"phone": data["phone"], "is_primary_mobile_no": 1}],
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	).insert(ignore_permissions=True)
	frappe.db.set_value("Customer", customer, "customer_primary_contact", contact.name)


def _demo_job(company):
	job = _json("demo_job.json")
	customer = _customer(job["customer"])
	address = _demo_address(customer, job.get("address"))
	_demo_contact(customer, job.get("contact"))
	site = create_tree(job["site"], customer, job["tree"], address=address)
	rooms = {
		r.location_name: r.name
		for r in frappe.get_all(
			"CI Location",
			filters={"customer": customer, "location_type": "Room"},
			fields=["name", "location_name"],
		)
	}
	quote = frappe.get_doc(
		{
			"doctype": "Quotation",
			"quotation_to": "Customer",
			"party_name": customer,
			"company": company,
			"transaction_date": nowdate(),
			"order_type": "Sales",
			"selling_price_list": "Standard Selling",
			"currency": _currency(),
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


def win_quote(quotation: str | None = None, commit: bool = True):
	"""Demo shortcut: submit the demo quote, make and submit its Sales Order, create the job tasks.

	bench --site <site> execute cascade_integration.demo.load.win_quote
	"""
	from erpnext.selling.doctype.quotation.quotation import make_sales_order
	from frappe.utils import add_days

	from cascade_integration.api.job import create_job_tasks

	quotation = quotation or run(commit=commit)
	quote = frappe.get_doc("Quotation", quotation)
	if quote.docstatus == 0:
		quote.submit()
	so = make_sales_order(quote.name)
	so.delivery_date = add_days(nowdate(), 60)
	for row in so.items:
		row.delivery_date = so.delivery_date
	so.insert()
	so.submit()
	result = create_job_tasks(so.name)
	demo_progress(result["project"])
	result["sales_order"] = so.name
	if commit:
		frappe.db.commit()
	print(
		f"Sales Order {so.name}, Project {result['project']}, {result['created']} tasks, board '{result['board']}'"
	)
	return result


def demo_progress(project: str, user: str | None = None):
	"""Make the demo job look mid-way: pre-wire done in most rooms, some trim under way,
	and the Great Room's open tasks assigned to ``user`` (default: whoever runs this)."""
	from frappe.desk.form.assign_to import add

	user = user or frappe.session.user
	tasks = frappe.get_all(
		"Task", filters={"project": project}, fields=["name", "ci_phase", "ci_location", "status"]
	)
	for t in tasks:
		room = (t.ci_location or "").rsplit(" / ", 1)[-1]
		status = None
		if t.ci_phase == "Pre-wire" and room not in ("Media Room", "Back Patio"):
			status = "Completed"
		elif t.ci_phase == "Trim" and room in ("Kitchen", "Great Room"):
			status = "Working"
		if status:
			frappe.db.set_value(
				"Task",
				t.name,
				{"status": status, "progress": 100 if status == "Completed" else 0},
				update_modified=False,
			)
		if room == "Great Room" and status != "Completed":
			add({"doctype": "Task", "name": t.name, "assign_to": [user]})
	project_doc = frappe.get_doc("Project", project)
	project_doc.update_percent_complete()
	project_doc.db_update()
