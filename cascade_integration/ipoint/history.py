"""Plan customers, addresses, contacts, projects and the invoice history.

Pure Python, like ``catalog``. How iPoint's records map (details in docs/ipoint-mapping.md):

* M_Contact keeps companies, people and jobs in one table. Top-level customers (and the few
  referral / other contacts) -> Customer. A job (QuickBooks "Customer:Job") is not a Customer:
  its invoices and projects go to the top customer, and the job's name is kept on them.
* M_Address -> Address linked to the top customer (billing and job-site flags kept).
* The person, email and phones on each customer or job -> Contact linked to the top customer.
* M_Projects -> Project (project number first in the name). A job with invoices but no iPoint
  project gets a Project of its own, so every invoice of a job can link to one.
* M_Invoice + lines + applied payments -> CI Legacy Invoice: a read-only copy that does not
  post to the ledger. Open balances are listed in open_ar.csv for the QuickBooks check;
  opening invoices for real AR come after that check.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from cascade_integration.ipoint import SOURCE_SYSTEM
from cascade_integration.ipoint.clean import (
	UniqueNames,
	block,
	country,
	date,
	docname,
	email,
	flag,
	key,
	num,
	phone,
	state,
	text,
)
from cascade_integration.ipoint.report import Exceptions
from cascade_integration.ipoint.source import Source

PAYMENT_METHODS = {
	"check": "Check",
	"cheque": "Check",
	"cash": "Cash",
	"visa": "Visa",
	"mastercard": "MasterCard",
	"americanexpress": "American Express",
	"amex": "American Express",
	"echeck": "E-Check",
	"discover": "Discover",
	"ach": "ACH",
	"wire": "Wire Transfer",
}
DOC_TYPES = {
	"invoice": "Invoice",
	"credit_memo": "Credit Memo",
	"recurring_template": "Recurring Template",
	"estimate": "Estimate",
	"void": "Void",
}


@dataclass
class HistoryPlan:
	customers: list[dict] = field(default_factory=list)
	addresses: list[dict] = field(default_factory=list)
	contacts: list[dict] = field(default_factory=list)
	projects: list[dict] = field(default_factory=list)
	invoices: list[dict] = field(default_factory=list)
	open_ar: list[dict] = field(default_factory=list)
	unapplied_payments: list[dict] = field(default_factory=list)
	checks: dict = field(default_factory=dict)
	exceptions: Exceptions = field(default_factory=Exceptions)

	def counts(self) -> dict[str, int]:
		return {
			"Customer": len(self.customers),
			"Address": len(self.addresses),
			"Contact": len(self.contacts),
			"Project": len(self.projects),
			"CI Legacy Invoice": len(self.invoices),
			"CI Legacy Invoice Line": sum(len(i["lines"]) for i in self.invoices),
			"CI Legacy Invoice Payment": sum(len(i["payments"]) for i in self.invoices),
		}


def plan_history(
	src: Source,
	code_by_id: dict[str, str] | None = None,
	stages: tuple[str, ...] = ("customers", "projects", "invoices"),
) -> HistoryPlan:
	"""``code_by_id``: M_Inventory.id -> item code from the catalog plan, to link invoice lines."""
	plan = HistoryPlan()
	ex = plan.exceptions
	contacts = src.read("customers.csv")
	by_id = {text(c["id"]): c for c in contacts}

	# ---- who is a customer, and the top customer of every contact
	def top_of(cid: str) -> str | None:
		seen = set()
		while cid in by_id and cid not in seen:
			seen.add(cid)
			parent = text(by_id[cid].get("id_Parent"))
			if not parent or parent not in by_id:
				return cid
			cid = parent
		return cid if cid in by_id else None

	top = {cid: top_of(cid) for cid in by_id}
	customer_ids = sorted({t for t in top.values() if t})
	names = UniqueNames()
	customer_name: dict[str, str] = {}
	dup_names = Counter(key(_display_name(by_id[c])) for c in customer_ids)
	for cid in customer_ids:
		c = by_id[cid]
		nm = _display_name(c) or f"iPoint contact {cid[:8]}"
		if dup_names[key(nm)] > 1:
			ex.add(
				"customers",
				"changed",
				"duplicate customer name",
				cid,
				nm,
				f"{dup_names[key(nm)]} customers share this name; QuickBooks name '{text(c.get('QuickBooks_FullName'))}'",
			)
		wanted = nm
		cname = names.take(
			wanted,
			suffix=text(c.get("QuickBooks_FullName"))
			if text(c.get("QuickBooks_FullName")) and key(c.get("QuickBooks_FullName")) != key(nm)
			else cid[:8],
		)
		customer_name[cid] = cname
		if text(c.get("role")) == "job":
			ex.add("customers", "changed", "job without a parent customer", cid, nm, "imported as a customer")
		notes = [block(c.get("Alert_Text")), block(c.get("notes"))]
		for i in range(1, 9):
			desc = text(c.get(f"Attribute_{i}_Desc"))
			val = text(c.get(f"Attribute_{i}_Value"))
			if desc and val:
				notes.append(f"{text(c.get(f'Attribute_{i}_Type'))}: {val} ({desc})")
		for extra, label in (
			("terms", "Terms"),
			("Sales_Tax_Code", "Tax code"),
			("Sales_Rep", "Sales rep"),
			("website", "Website"),
		):
			if text(c.get(extra)):
				notes.append(f"{label} in iPoint: {text(c.get(extra))}")
		plan.customers.append(
			{
				"customer_name": cname,
				"customer_type": "Company" if text(c.get("company")) else "Individual",
				"disabled": int(text(c.get("active")) == "0" or flag(c.get("archive"))),
				"customer_details": "\n".join(n for n in notes if n) or None,
				"ci_quickbooks_id": text(c.get("id_QuickBooks")) or None,
				"ci_source_system": SOURCE_SYSTEM,
				"ci_source_id": cid,
			}
		)

	def customer_of(cid: str) -> str | None:
		t = top.get(text(cid))
		return customer_name.get(t) if t else None

	def job_of(cid: str) -> str | None:
		cid = text(cid)
		c = by_id.get(cid)
		if c and top.get(cid) != cid:
			return _display_name(c)
		return None

	if "customers" in stages:
		_plan_addresses(src, plan, by_id, customer_of)
		_plan_contacts(src, plan, contacts, customer_of)

	projects_by_id: dict[str, str] = {}
	job_project: dict[str, str] = {}
	if "projects" in stages or "invoices" in stages:
		projects_by_id, job_project = _plan_projects(src, plan, by_id, customer_of, job_of, top)
	if "invoices" in stages:
		_plan_invoices(src, plan, by_id, customer_of, job_of, projects_by_id, job_project, code_by_id or {})
	if "projects" not in stages:
		plan.projects = []
	return plan


def _display_name(c: dict) -> str:
	company = docname(c.get("company"))
	full = docname(c.get("nameFull")) or docname(f"{text(c.get('nameFirst'))} {text(c.get('nameLast'))}")
	return company or full


def _plan_addresses(src, plan, by_id, customer_of):
	ex = plan.exceptions
	primary_of: dict[str, str] = {}
	site_of: dict[str, str] = {}
	for c in by_id.values():
		if text(c.get("primaryAddress")):
			primary_of.setdefault(text(c["primaryAddress"]), text(c["id"]))
		if text(c.get("id_Site_Address")):
			site_of.setdefault(text(c["id_Site_Address"]), text(c["id"]))
	seen = set()
	for a in src.read("addresses.csv"):
		aid = text(a["id"])
		owner = text(a.get("id_Contact"))
		cust = customer_of(owner)
		if not cust:
			if text(a.get("owner_type")) != "vendor":
				ex.add("customers", "skipped", "address without a customer", aid, text(a.get("address1")))
			continue
		line1 = text(a.get("address1"), 240)
		city = text(a.get("addressCity"), 140)
		if not line1:
			ex.add("customers", "skipped", "address without a street", aid, cust)
			continue
		if not city:
			ex.add("customers", "changed", "address without a city", aid, cust, "city set to '-'")
			city = "-"
		ctry, known = country(a.get("country"))
		if not known:
			ex.add(
				"customers", "changed", "unknown country", aid, cust, f"'{text(a.get('country'))}' -> {ctry}"
			)
		dedupe = (cust, line1.casefold(), city.casefold())
		if dedupe in seen:
			ex.add("customers", "skipped", "duplicate address", aid, cust, line1)
			continue
		seen.add(dedupe)
		is_billing = flag(a.get("derived_is_billing"))
		is_site = flag(a.get("derived_is_site"))
		owner_row = by_id.get(owner, {})
		title = _display_name(owner_row) or cust
		plan.addresses.append(
			{
				"address_title": docname(title, 140),
				"address_type": "Billing" if is_billing else "Shipping",
				"address_line1": line1,
				"address_line2": text(a.get("address2"), 240) or None,
				"city": city,
				"state": state(a.get("addressState")) or None,
				"pincode": text(a.get("addressZip"), 20) or None,
				"country": ctry,
				"is_primary_address": int(
					primary_of.get(aid) == owner
					and customer_of(owner) == cust
					and owner == _top_id(owner_row, by_id)
				),
				"is_shipping_address": int(
					is_site and site_of.get(aid) == owner and owner == _top_id(owner_row, by_id)
				),
				"customer": cust,
				"ci_source_system": SOURCE_SYSTEM,
				"ci_source_id": aid,
			}
		)


def _top_id(row, by_id):
	cid = text(row.get("id"))
	seen = set()
	while cid in by_id and text(by_id[cid].get("id_Parent")) in by_id and cid not in seen:
		seen.add(cid)
		cid = text(by_id[cid]["id_Parent"])
	return cid


def _plan_contacts(src, plan, contacts, customer_of):
	ex = plan.exceptions
	extra = defaultdict(list)
	for a in src.read("contact_attributes.csv"):
		extra[text(a.get("contact"))].append(text(a.get("attribute")))
	for c in contacts:
		cid = text(c["id"])
		cust = customer_of(cid)
		if not cust:
			continue
		first = text(c.get("nameFirst"), 100)
		last = text(c.get("nameLast"), 100)
		emails, phones = [], []
		values = [c.get("email")] + [c.get(f"Attribute_{i}_Value") for i in range(1, 9)] + extra.get(cid, [])
		bad = []
		for v in values:
			if not text(v):
				continue
			if "@" in text(v):
				e = email(v)
				if e and e not in emails:
					emails.append(e)
				elif not e:
					bad.append(text(v))
			else:
				p = phone(v)
				if p and p not in phones:
					phones.append(p)
		for v in (c.get("phone_Main"), c.get("phone_Mobile")):
			p = phone(v)
			if p and p not in phones:
				phones.append(p)
		if bad:
			ex.add("customers", "changed", "email address not valid", cid, cust, "; ".join(bad))
		if not (first or last) and not emails and not phones:
			continue
		if not first:
			first = last or text(c.get("company"), 100) or text(c.get("nameFull"), 100) or cust[:100]
			last = "" if first == last else last
		plan.contacts.append(
			{
				"first_name": first,
				"last_name": last or None,
				"designation": text(c.get("job_Title"), 140) or None,
				"email_ids": [{"email_id": e, "is_primary": int(i == 0)} for i, e in enumerate(emails)],
				"phone_nos": [{"phone": p, "is_primary_phone": int(i == 0)} for i, p in enumerate(phones)],
				"customer": cust,
				"is_primary_contact": int(text(c.get("role")) != "job"),
				"ci_source_system": SOURCE_SYSTEM,
				"ci_source_id": cid,
			}
		)


def _plan_projects(src, plan, by_id, customer_of, job_of, top):
	ex = plan.exceptions
	names = UniqueNames()
	projects_by_id: dict[str, str] = {}
	count_by_job: Counter = Counter()
	rows = src.read("projects.csv")
	for p in rows:
		number = text(p.get("id_Serial"))
		title = docname(p.get("name")) or docname(p.get("Project_Name")) or "Project"
		pname = names.take(f"{number} {title}".strip() if number else title, suffix=text(p["id"])[:8])
		client = text(p.get("Client"))
		cust = customer_of(client)
		if not cust:
			ex.add(
				"projects",
				"changed",
				"project without a customer",
				text(p["id"]),
				pname,
				"no customer in iPoint" if not client else f"client {client} is not in the contacts",
			)
		status = "Open"
		if text(p.get("Status")) == "Declined":
			status = "Cancelled"
		elif flag(p.get("archive")):
			status = "Completed"
		projects_by_id[text(p["id"])] = pname
		if client and top.get(client) != client:
			count_by_job[client] += 1
		notes = [block(p.get("description")), block(p.get("notes"))]
		if text(p.get("phase")):
			notes.append(f"iPoint phase: {text(p.get('phase'))}")
		if text(p.get("supervisor_Name")):
			notes.append(f"Supervisor in iPoint: {text(p.get('supervisor_Name'))}")
		plan.projects.append(
			{
				"project_name": pname,
				"customer": cust,
				"status": status,
				"is_active": "No" if status != "Open" else "Yes",
				"expected_start_date": date(p.get("z_creationTimestamp")),
				"notes": "\n\n".join(n for n in notes if n) or None,
				"ci_ipoint_job": job_of(client),
				"ci_source_system": SOURCE_SYSTEM,
				"ci_source_id": text(p["id"]),
			}
		)
	# A job with exactly one iPoint project uses it for invoices that name no project.
	job_project: dict[str, str] = {}
	for p in rows:
		client = text(p.get("Client"))
		if count_by_job.get(client) == 1:
			job_project[client] = projects_by_id[text(p["id"])]
	# Jobs with invoices but no iPoint project get a project of their own.
	invoiced_jobs = Counter()
	for inv in src.read("invoices.csv"):
		cid = text(inv.get("id_Contact")) or text(inv.get("resolved_customer_id"))
		if cid in by_id and top.get(cid) != cid and not text(inv.get("id_Project")):
			invoiced_jobs[cid] += 1
	for cid in sorted(invoiced_jobs):
		if cid in job_project or count_by_job.get(cid):
			continue
		job = by_id[cid]
		pname = names.take(f"Job: {_display_name(job)}", suffix=cid[:8])
		job_project[cid] = pname
		plan.projects.append(
			{
				"project_name": pname,
				"customer": customer_of(cid),
				"status": "Completed" if text(job.get("active")) == "0" else "Open",
				"is_active": "No" if text(job.get("active")) == "0" else "Yes",
				"expected_start_date": date(job.get("Date_Created")),
				"notes": "Made from an iPoint job (QuickBooks Customer:Job) that has invoices but no iPoint project.",
				"ci_ipoint_job": _display_name(job),
				"ci_source_system": SOURCE_SYSTEM,
				"ci_source_id": f"job:{cid}",
			}
		)
	ex.add(
		"projects",
		"note",
		"project made from a job",
		"",
		"",
		f"{sum(1 for p in plan.projects if p['ci_source_id'].startswith('job:'))} jobs",
	)
	return projects_by_id, job_project


def _plan_invoices(src, plan, by_id, customer_of, job_of, projects_by_id, job_project, code_by_id):
	ex = plan.exceptions
	lines_by_inv = defaultdict(list)
	for li in src.read("invoice_lines.csv"):
		lines_by_inv[text(li.get("id_Invoice"))].append(li)
	payments = {text(p["id"]): p for p in src.read("payments.csv")}
	applied_by_inv = defaultdict(list)
	applied_by_payment = Counter()
	for a in src.read("payments_applied.csv"):
		applied_by_inv[text(a.get("id_Invoice"))].append(a)
		applied_by_payment[text(a.get("id_Payment_Received"))] += num(a.get("Amount_Applied"))
	invoices = src.read("invoices.csv")
	known_inv = {text(i["id"]) for i in invoices}
	orphan_lines = sum(len(v) for k, v in lines_by_inv.items() if k not in known_inv)
	if orphan_lines:
		ex.add("invoices", "skipped", "invoice line without an invoice", "", "", f"{orphan_lines} lines")

	names = UniqueNames()
	totals = Counter()
	for inv in sorted(invoices, key=lambda i: (num(i.get("id_Serial"), 0), text(i["id"]))):
		iid = text(inv["id"])
		number = text(inv.get("id_Serial"))
		doc_type = DOC_TYPES.get(text(inv.get("doc_type")), text(inv.get("doc_type")).title() or "Invoice")
		base = f"iP-{number}" if number else f"iP-{iid[:8]}"
		if doc_type == "Recurring Template":
			base = f"{base}-T"
		name = names.take(base)
		if name != base:
			ex.add("invoices", "changed", "invoice number used twice", iid, base, f"kept as {name}")
		cid = text(inv.get("id_Contact")) or text(inv.get("resolved_customer_id"))
		cust = customer_of(cid) or customer_of(inv.get("resolved_customer_id"))
		if not cust:
			ex.add(
				"invoices", "changed", "invoice without a customer", iid, name, f"contact '{cid}' not found"
			)
		project = projects_by_id.get(text(inv.get("id_Project")))
		if text(inv.get("id_Project")) and not project:
			ex.add("invoices", "changed", "project not found", iid, name, text(inv.get("id_Project")))
		project = project or job_project.get(cid)
		lines = []
		for li in sorted(
			lines_by_inv.get(iid, []), key=lambda r: (num(r.get("Sort_Order"), 0), num(r.get("id_Serial"), 0))
		):
			qty = abs(num(li.get("qty_Out"), 0) or 0) or num(li.get("qty_In_Credit_Memo"), 0) or 0
			if not (
				text(li.get("id_Item"))
				or text(li.get("item"))
				or text(li.get("description"))
				or qty
				or num(li.get("unit_Price_Extended"))
			):
				totals["empty lines"] += 1
				continue
			item_code = code_by_id.get(text(li.get("id_Item"))) if text(li.get("id_Item")) else None
			if text(li.get("id_Item")) and not item_code:
				ex.add(
					"invoices",
					"changed",
					"line item not in catalog",
					text(li["id"]),
					name,
					text(li.get("item")),
				)
			lines.append(
				{
					"item_code": item_code,
					"item_name": text(li.get("item"), 140) or None,
					"part_number": text(li.get("part_number"), 140) or None,
					"description": block(li.get("description")) or None,
					"qty": qty,
					"uom": text(li.get("Units"), 20) or None,
					"rate": num(li.get("unit_Price")),
					"amount": num(li.get("unit_Price_Extended")),
					"unit_cost": num(li.get("unit_Cost")),
					"is_labor": int(flag(li.get("flag_labor"))),
					"labor_hours": num(li.get("labor_Time"), 0),
					"taxable": int(flag(li.get("taxable"))),
					"hidden": int(flag(li.get("flag_Hidden"))),
					"is_summary": int(flag(li.get("flag_Summary"))),
					"source_id": text(li["id"]),
				}
			)
		pays = []
		for a in applied_by_inv.get(iid, []):
			pay = payments.get(text(a.get("id_Payment_Received")), {})
			method = PAYMENT_METHODS.get(
				key(pay.get("Name_Payment_Method")), text(pay.get("Name_Payment_Method")).title() or None
			)
			if not pay:
				ex.add(
					"invoices",
					"changed",
					"applied payment not found",
					text(a["id"]),
					name,
					"kept the amount without payment details",
				)
			pays.append(
				{
					"payment_date": date(pay.get("TxnDate")) or date(a.get("Creation_Date")),
					"method": method,
					"reference": text(pay.get("RefNumber"), 140) or None,
					"check_number": text(pay.get("Check_Number"), 140) or None,
					"amount_applied": num(a.get("Amount_Applied")),
					"payment_amount": num(pay.get("Payment_Amount")) if pay else None,
					"memo": text(pay.get("memo"), 140) or None,
					"source_id": text(a["id"]),
				}
			)
		subtotal = num(inv.get("Subtotal_Stored"))
		grand = num(inv.get("total_Grand_Stored"))
		paid = num(inv.get("total_Paid"))
		due = num(inv.get("total_Due_Stored"))
		diff = num(inv.get("subtotal_minus_lines"), 0)
		if diff and abs(diff) >= 0.01:
			ex.add(
				"invoices", "note", "lines do not add up to the subtotal", iid, name, f"difference {diff:.2f}"
			)
		status = text(inv.get("status"), 140)
		plan.invoices.append(
			{
				"name": name,
				"invoice_number": number,
				"doc_type": doc_type,
				"status": status or None,
				"customer": cust,
				"job_name": job_of(cid),
				"project": project,
				"proposal_name": text(inv.get("design_Name"), 140) or None,
				"payment_stage": text(inv.get("Design_Payment_Name"), 140) or None,
				"invoice_date": date(inv.get("Creation_Date")),
				"due_date": date(inv.get("date_Due")),
				"date_paid": date(inv.get("Date_Paid")),
				"terms": text(inv.get("Terms"), 140) or None,
				"sales_rep": text(inv.get("Sales_Rep_Name"), 140) or None,
				"class": text(inv.get("Class"), 140) or None,
				"po_number": text(inv.get("po"), 140) or None,
				"tax_rate": num(inv.get("SalesTax_Rate")),
				"subtotal": subtotal,
				"tax": num(inv.get("Tax_Due_Stored")),
				"grand_total": grand,
				"paid": paid,
				"outstanding": due,
				"bill_to": _addr(inv, "bill_to_Address", "Street", "City", "State", "Zip", "Name"),
				"ship_to": _addr(inv, "Ship_to_Address", "Street", "City", "State", "Zip", "Name"),
				"notes_printed": block(inv.get("notes_Printed")) or None,
				"notes_internal": block(inv.get("notes_Internal")) or None,
				"lines": lines,
				"payments": pays,
				"ci_source_system": SOURCE_SYSTEM,
				"ci_source_id": iid,
			}
		)
		if due > 0.005:
			totals[f"open {doc_type}"] += 1
			totals[f"open {doc_type} amount"] += due
		if due > 0.005 and doc_type != "Invoice":
			ex.add(
				"invoices",
				"note",
				f"balance on a {doc_type.lower()}",
				iid,
				name,
				f"{due:.2f} due; not counted as AR",
			)
		if doc_type == "Invoice":
			totals["invoices"] += 1
			totals["subtotal"] += subtotal
			totals["grand_total"] += grand
			totals["paid"] += paid
			if due > 0.005:
				totals["open_count"] += 1
				totals["open_amount"] += due
				plan.open_ar.append(
					{
						"invoice": name,
						"invoice_date": date(inv.get("Creation_Date")),
						"due_date": date(inv.get("date_Due")),
						"customer": cust,
						"quickbooks_customer": text(by_id.get(cid, {}).get("QuickBooks_FullName"))
						or text(by_id.get(cid, {}).get("nameFull")),
						"job": job_of(cid),
						"project": project,
						"status": status,
						"grand_total": round(grand, 2),
						"paid": round(paid, 2),
						"outstanding": round(due, 2),
						"days_old": None,
					}
				)
	for pid, pay in payments.items():
		amount = num(pay.get("Payment_Amount"))
		left = round(amount - applied_by_payment.get(pid, 0), 2)
		if left > 0.005:
			plan.unapplied_payments.append(
				{
					"payment": pid,
					"date": date(pay.get("TxnDate")),
					"customer": customer_of(pay.get("id_Customer")),
					"method": text(pay.get("Name_Payment_Method")),
					"reference": text(pay.get("RefNumber")),
					"amount": amount,
					"unapplied": left,
				}
			)
	plan.checks = {
		"invoices (doc type Invoice)": totals["invoices"],
		"sum of subtotals": round(totals["subtotal"], 2),
		"sum of grand totals": round(totals["grand_total"], 2),
		"sum paid": round(totals["paid"], 2),
		"open invoices": totals["open_count"],
		"open balance": round(totals["open_amount"], 2),
		"balance on other document types (not AR)": {
			k[5:-7]: round(v, 2)
			for k, v in totals.items()
			if k.startswith("open ")
			and k.endswith(" amount")
			and k not in ("open_amount", "open Invoice amount")
		},
		"empty invoice lines left out": totals["empty lines"],
		"payments not fully applied": len(plan.unapplied_payments),
		"unapplied amount": round(sum(p["unapplied"] for p in plan.unapplied_payments), 2),
	}


def _addr(inv, prefix, *parts):
	_street, city, st, zp, name = (text(inv.get(f"{prefix}{p}")) for p in parts)
	lines = [
		name,
		block(inv.get(f"{prefix}Street")),
		" ".join(x for x in (f"{city}," if city else "", st, zp) if x),
	]
	return "\n".join(x for x in lines if x) or None
