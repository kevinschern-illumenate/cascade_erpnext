# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Progress billing: CI Pay Application (G702 / G703 style) and the job financials summary.

A pay application belongs to a submitted Sales Order (and its Project). Its schedule of values
is built from the order by system, with equipment and labor on separate lines, plus one line per
approved change order (see ``billing_math``). Each period the office enters percent complete or
the amount of work, and materials stored on site; "Fill from Job Progress" suggests percents from
completed task hours and delivered equipment.

Submitting it makes a Sales Invoice for the gross amount earned this period (one line per
schedule line), and a Journal Entry that moves this period's retainage from the customer's
receivable to a separate Retainage Receivable account. Releasing retainage on the final
application moves it back so it can be collected.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from cascade_integration.cascade_integration import billing_math

DOCTYPE = "CI Pay Application"
BILLING_ITEM = "PROGRESS-BILLING"
LINE_INPUTS = ("this_period", "materials_stored")
LINE_COMPUTED = (
	"line_no",
	"description",
	"scheduled_value",
	"change_order",
	"line_key",
	"from_previous",
	"previous_stored",
	"total_completed",
	"percent_complete",
	"balance_to_finish",
	"retainage",
	"billed_this_period",
)


# ---------------------------------------------------------------------------
# Schedule of values


def _system_order() -> dict:
	return {r.name: cint(r.sort_order) for r in frappe.get_all("CI System", fields=["name", "sort_order"])}


def approved_change_orders(sales_order: str) -> list[dict]:
	out = []
	for co in frappe.get_all(
		"CI Change Order",
		filters={"sales_order": sales_order, "docstatus": 1},
		fields=["name", "title", "billable", "price_change"],
		order_by="approved_on asc, creation asc",
	):
		co["items"] = frappe.get_all(
			"CI Change Order Item",
			filters={"parent": co.name, "parenttype": "CI Change Order"},
			fields=["system", "line_type", "amount"],
		)
		out.append(co)
	return out


def schedule_of_values(sales_order: str) -> list[dict]:
	so = frappe.get_doc("Sales Order", sales_order)
	rows = [
		{"system": r.get("ci_system"), "line_type": r.get("ci_line_type"), "amount": flt(r.amount)}
		for r in so.items
	]
	return billing_math.build_sov(rows, approved_change_orders(sales_order), _system_order())


def _previous(doc):
	filters = {"sales_order": doc.sales_order, "docstatus": 1}
	if not doc.is_new():
		filters["name"] = ("!=", doc.name)
	name = frappe.db.get_value(DOCTYPE, filters, "name", order_by="application_no desc")
	return frappe.get_doc(DOCTYPE, name) if name else None


def _line_dicts(doc) -> list[dict]:
	return [{f: row.get(f) for f in (*LINE_COMPUTED, *LINE_INPUTS)} for row in doc.lines]


def _build_lines(doc, keep: dict | None = None):
	"""(Re)build the lines from the order, keeping this period's entries by line key."""
	keep = keep or {}
	prev = _previous(doc)
	lines = schedule_of_values(doc.sales_order)
	for line in lines:
		if line["line_key"] in keep:
			line.update(keep[line["line_key"]])
	billing_math.carry_forward(lines, _line_dicts(prev) if prev else [])
	doc.set("lines", [])
	for line in lines:
		doc.append("lines", line)


# ---------------------------------------------------------------------------
# Controller hooks


def validate(doc):
	so = frappe.get_doc("Sales Order", doc.sales_order)
	if so.docstatus != 1:
		frappe.throw(_("Pay applications are made against a submitted Sales Order."))
	other_draft = frappe.db.get_value(
		DOCTYPE, {"sales_order": doc.sales_order, "docstatus": 0, "name": ("!=", doc.name or "")}
	)
	if other_draft:
		frappe.throw(
			_("Pay application {0} for this order is still a draft. Submit or delete it first.").format(
				other_draft
			)
		)

	prev = _previous(doc)
	doc.application_no = (cint(prev.application_no) + 1) if prev else 1
	if not doc.lines:
		_build_lines(doc)

	lines = _line_dicts(doc)
	summary = billing_math.compute(
		lines,
		flt(doc.retainage_pct),
		bool(cint(doc.release_retainage)),
		previous={
			"total_earned_less_retainage": prev.total_earned_less_retainage if prev else 0,
			"total_retainage": prev.total_retainage if prev else 0,
		},
		previous_line_keys={row.line_key for row in prev.lines} if prev else set(),
	)
	for row, line in zip(doc.lines, lines, strict=True):
		row.update({f: line[f] for f in LINE_COMPUTED if f in line})
		if flt(row.scheduled_value) > 0 and flt(row.total_completed) > flt(row.scheduled_value) + 0.005:
			frappe.throw(
				_("Line {0} ({1}) bills more than its scheduled value.").format(row.line_no, row.description)
			)
	doc.update(summary)


def on_submit(doc):
	if flt(doc.gross_this_period) < 0:
		frappe.throw(_("This application bills less than the last one. Make a credit note instead."))
	if flt(doc.gross_this_period):
		doc.db_set("sales_invoice", _make_invoice(doc))
	if flt(doc.retainage_this_period):
		doc.db_set("retainage_entry", _make_retainage_entry(doc))


def on_cancel(doc):
	later = frappe.db.get_value(
		DOCTYPE,
		{"sales_order": doc.sales_order, "docstatus": 1, "application_no": (">", doc.application_no)},
	)
	if later:
		frappe.throw(_("Cancel the later pay application {0} first.").format(later))
	doc.flags.ignore_links = True
	for doctype, name in (("Journal Entry", doc.retainage_entry), ("Sales Invoice", doc.sales_invoice)):
		if name and frappe.db.get_value(doctype, name, "docstatus") == 1:
			linked = frappe.get_doc(doctype, name)
			linked.flags.ignore_links = True
			linked.cancel()


# ---------------------------------------------------------------------------
# Accounting


def _billing_item() -> str:
	if not frappe.db.exists("Item", BILLING_ITEM):
		group = "Services" if frappe.db.exists("Item Group", "Services") else "All Item Groups"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": BILLING_ITEM,
				"item_name": "Progress Billing",
				"item_group": group,
				"stock_uom": "Nos",
				"is_stock_item": 0,
				"is_sales_item": 1,
				"is_purchase_item": 0,
				"description": "Progress billing against a schedule of values (pay application).",
			}
		).insert(ignore_permissions=True)
	return BILLING_ITEM


def retainage_account(company: str) -> str:
	"""A Receivable account next to the company's debtors account, made on first use."""
	abbr = frappe.get_cached_value("Company", company, "abbr")
	name = f"Retainage Receivable - {abbr}"
	if frappe.db.exists("Account", name):
		return name
	debtors = frappe.get_cached_value("Company", company, "default_receivable_account")
	parent = frappe.db.get_value("Account", debtors, "parent_account")
	account = frappe.get_doc(
		{
			"doctype": "Account",
			"account_name": "Retainage Receivable",
			"company": company,
			"parent_account": parent,
			"account_type": "Receivable",
			"root_type": "Asset",
			"report_type": "Balance Sheet",
		}
	).insert(ignore_permissions=True)
	return account.name


def _make_invoice(doc) -> str:
	item = _billing_item()
	si = frappe.new_doc("Sales Invoice")
	si.customer = doc.customer
	si.company = doc.company
	si.currency = doc.currency
	si.posting_date = doc.application_date
	si.set_posting_time = 1
	si.project = doc.project
	si.ci_pay_application = doc.name
	si.remarks = _("Pay application {0} for {1}, period to {2}").format(
		doc.application_no, doc.sales_order, doc.period_to
	)
	rows = [row for row in doc.lines if flt(row.billed_this_period)]
	if any(flt(row.billed_this_period) < 0 for row in rows):
		# A deductive change order credited this period: one net line (ERPNext rejects negative
		# rates by default); the continuation sheet carries the detail.
		label = _("Pay application {0}, period to {1} (see continuation sheet)").format(
			doc.application_no, doc.period_to
		)
		lines = [(label, flt(doc.gross_this_period))]
	else:
		lines = [(f"{row.line_no}. {row.description}", flt(row.billed_this_period)) for row in rows]
	for label, amount in lines:
		si.append(
			"items",
			{
				"item_code": item,
				"item_name": label[:140],
				"description": label,
				"qty": 1,
				"rate": amount,
				"project": doc.project,
			},
		)
	si.set("taxes", [])
	si.taxes_and_charges = None
	si.insert()
	si.submit()
	return si.name


def _make_retainage_entry(doc) -> str:
	from erpnext.accounts.party import get_party_account

	amount = flt(doc.retainage_this_period)
	debtors = get_party_account("Customer", doc.customer, doc.company)
	retain = retainage_account(doc.company)
	held = {
		"account": retain,
		"party_type": "Customer",
		"party": doc.customer,
		"project": doc.project,
	}
	receivable = {
		"account": debtors,
		"party_type": "Customer",
		"party": doc.customer,
		"project": doc.project,
	}
	receivables = [receivable]
	if amount > 0:
		held["debit_in_account_currency"] = amount
		receivable["credit_in_account_currency"] = amount
		if doc.sales_invoice:
			receivable["reference_type"] = "Sales Invoice"
			receivable["reference_name"] = doc.sales_invoice
	else:
		# Released: put each earlier invoice's retainage back on that invoice, so the client
		# pays it against the invoice it was held from.
		held["credit_in_account_currency"] = -amount
		receivables = []
		left = -amount
		for prior in frappe.get_all(
			DOCTYPE,
			filters={
				"sales_order": doc.sales_order,
				"docstatus": 1,
				"name": ("!=", doc.name),
				"retainage_this_period": (">", 0),
			},
			fields=["sales_invoice", "retainage_this_period"],
			order_by="application_no asc",
		):
			share = min(flt(prior.retainage_this_period), left)
			if share <= 0 or not prior.sales_invoice:
				continue
			receivables.append(
				{
					**receivable,
					"debit_in_account_currency": share,
					"reference_type": "Sales Invoice",
					"reference_name": prior.sales_invoice,
				}
			)
			left = flt(left - share, 2)
		if left > 0:
			receivables.append({**receivable, "debit_in_account_currency": left})
	je = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": "Journal Entry",
			"company": doc.company,
			"posting_date": doc.application_date,
			"user_remark": _("Retainage {0} on pay application {1} ({2})").format(
				_("held") if amount > 0 else _("released"), doc.application_no, doc.name
			),
			"accounts": [held, *receivables],
		}
	)
	je.insert()
	je.submit()
	return je.name


# ---------------------------------------------------------------------------
# Whitelisted


def _draft(name: str):
	doc = frappe.get_doc(DOCTYPE, name)
	doc.check_permission("write")
	if doc.docstatus != 0:
		frappe.throw(_("Only a draft pay application can be changed."))
	return doc


@frappe.whitelist(methods=["POST"])
def refresh_lines(pay_application: str) -> int:
	"""Rebuild the schedule (e.g. after a change order was approved), keeping this period's entries."""
	doc = _draft(pay_application)
	keep = {row.line_key: {f: row.get(f) for f in LINE_INPUTS} for row in doc.lines}
	_build_lines(doc, keep)
	doc.save()
	return len(doc.lines)


def _task_system_map() -> tuple[dict, dict]:
	packages = {p.name: p.system for p in frappe.get_all("CI Package", fields=["name", "system"])}
	items = {i.name: i.ci_system for i in frappe.get_all("Item", fields=["name", "ci_system"])}
	return packages, items


def progress_by_line(sales_order: str) -> dict[str, float]:
	"""Suggested percent complete per line key, from task hours and delivered equipment."""
	so = frappe.get_doc("Sales Order", sales_order)
	pct: dict[str, float] = {}

	# Equipment: delivered value over ordered value, by system (and by change order).
	ordered, delivered = {}, {}
	for r in so.items:
		keys = [billing_math.line_key(r.get("ci_system"), r.get("ci_line_type"))]
		if r.get("ci_change_order"):
			keys.append(billing_math.CO_PREFIX + r.ci_change_order)
		for key in keys:
			if r.get("ci_line_type") == "Labor" and not key.startswith(billing_math.CO_PREFIX):
				continue
			ordered[key] = ordered.get(key, 0) + flt(r.qty) * flt(r.rate)
			delivered[key] = delivered.get(key, 0) + flt(r.delivered_qty) * flt(r.rate)
	for key, value in ordered.items():
		if value:
			pct[key] = delivered[key] / value * 100

	# Labor: completed task hours over task hours, by system (and by change order).
	if so.project:
		packages, items = _task_system_map()
		est, done = {}, {}
		for t in frappe.get_all(
			"Task",
			filters={"project": so.project, "status": ("!=", "Cancelled")},
			fields=["status", "expected_time", "ci_package", "ci_item", "ci_change_order"],
		):
			system = packages.get(t.ci_package) or items.get(t.ci_item)
			key = (
				billing_math.CO_PREFIX + t.ci_change_order
				if t.ci_change_order
				else billing_math.line_key(system, "Labor")
			)
			hours = flt(t.expected_time)
			est[key] = est.get(key, 0) + hours
			if t.status == "Completed":
				done[key] = done.get(key, 0) + hours
		for key, hours in est.items():
			if hours:
				labor = done.get(key, 0) / hours * 100
				# A change order line has equipment and labor: take the lower of the two.
				pct[key] = (
					min(pct[key], labor) if key in pct and key.startswith(billing_math.CO_PREFIX) else labor
				)
	return {k: round(v, 2) for k, v in pct.items()}


@frappe.whitelist(methods=["POST"])
def fill_from_progress(pay_application: str) -> dict:
	"""Set each line's % complete from job progress, never below what is already billed."""
	doc = _draft(pay_application)
	suggested = progress_by_line(doc.sales_order)
	changed = 0
	for row in doc.lines:
		if flt(row.scheduled_value) < 0:
			target = 100.0  # deductive change order: credit it in full
		else:
			target = suggested.get(row.line_key)
		if target is None:
			continue
		line = {f: row.get(f) for f in ("scheduled_value", "from_previous", "materials_stored")}
		billing_math.set_percent(line, target)
		if flt(line["this_period"]) > flt(row.this_period) or flt(row.scheduled_value) < 0:
			row.this_period = (
				max(flt(line["this_period"]), 0) if flt(row.scheduled_value) >= 0 else line["this_period"]
			)
			changed += 1
	doc.save()
	return {"changed": changed, "current_payment_due": doc.current_payment_due}


@frappe.whitelist()
def job_financials(project: str) -> dict:
	"""Contract, change orders, billing, retainage, cost and hours for one job."""
	proj = frappe.get_doc("Project", project)
	proj.check_permission("read")
	orders = frappe.get_all(
		"Sales Order",
		filters={"project": project, "docstatus": 1},
		fields=["name", "net_total", "currency"],
	)
	if proj.sales_order and proj.sales_order not in {o.name for o in orders}:
		so = frappe.db.get_value(
			"Sales Order", proj.sales_order, ["name", "net_total", "currency"], as_dict=True
		)
		if so:
			orders.append(so)
	so_names = [o.name for o in orders] or [""]
	contract = sum(flt(o.net_total) for o in orders)

	cos = frappe.get_all(
		"CI Change Order",
		filters={"sales_order": ("in", so_names), "docstatus": ("<", 2)},
		fields=[
			"name",
			"title",
			"status",
			"reason",
			"billable",
			"price_change",
			"cost_change",
			"hours_change",
			"docstatus",
		],
		order_by="creation asc",
	)
	approved = [c for c in cos if c.docstatus == 1]
	pending = [c for c in cos if c.docstatus == 0 and c.status in ("Draft", "Sent")]
	co_total = sum(flt(c.price_change) for c in approved)

	apps = frappe.get_all(
		DOCTYPE,
		filters={"sales_order": ("in", so_names), "docstatus": ("<", 2)},
		fields=[
			"name",
			"application_no",
			"period_to",
			"docstatus",
			"total_completed_stored",
			"total_retainage",
			"current_payment_due",
			"sales_invoice",
		],
		order_by="application_no asc",
	)
	last = next((a for a in reversed(apps) if a.docstatus == 1), None)

	invoices = frappe.get_all(
		"Sales Invoice",
		filters={"project": project, "docstatus": 1},
		fields=["grand_total", "outstanding_amount"],
	)
	billed = sum(flt(i.grand_total) for i in invoices)
	outstanding = sum(flt(i.outstanding_amount) for i in invoices)

	est_cost = 0.0
	for o in orders:
		for r in frappe.get_all(
			"Sales Order Item",
			filters={"parent": o.name},
			fields=["qty", "ci_unit_cost"],
		):
			est_cost += flt(r.qty) * flt(r.ci_unit_cost)
	tasks = frappe.get_all(
		"Task",
		filters={"project": project, "status": ("!=", "Cancelled")},
		fields=["expected_time", "actual_time"],
	)
	cost_to_date = (
		flt(proj.total_costing_amount)
		+ flt(proj.total_purchase_cost)
		+ flt(proj.total_consumed_material_cost)
	)

	return {
		"project": proj.name,
		"project_name": proj.project_name,
		"currency": (orders[0].currency if orders else None),
		"percent_complete": flt(proj.percent_complete, 1),
		"orders": so_names if orders else [],
		"original_contract": flt(contract - co_total, 2),
		"approved_change_orders": flt(co_total, 2),
		"revised_contract": flt(contract, 2),
		"pending_change_orders": flt(sum(flt(c.price_change) for c in pending), 2),
		"change_orders": cos,
		"billed": flt(billed, 2),
		"outstanding": flt(outstanding, 2),
		# The retainage entry moves retainage out of the invoices' outstanding amounts.
		"received": flt(billed - outstanding - (flt(last.total_retainage) if last else 0), 2),
		"retainage_held": flt(last.total_retainage if last else 0, 2),
		"left_to_bill": flt(contract - (flt(last.total_completed_stored) if last else billed), 2),
		"pay_applications": apps,
		"estimated_cost": flt(est_cost, 2),
		"cost_to_date": flt(cost_to_date, 2),
		"labor_cost": flt(proj.total_costing_amount, 2),
		"purchase_cost": flt(proj.total_purchase_cost, 2),
		"material_cost": flt(proj.total_consumed_material_cost, 2),
		"est_hours": flt(sum(flt(t.expected_time) for t in tasks), 2),
		"logged_hours": flt(sum(flt(t.actual_time) for t in tasks), 2),
	}


def project_dashboard(data):
	data.setdefault("transactions", []).append({"label": _("Cascade"), "items": ["CI Change Order", DOCTYPE]})
	return data


def sales_order_dashboard(data):
	data.setdefault("transactions", []).append({"label": _("Cascade"), "items": ["CI Change Order", DOCTYPE]})
	return data
