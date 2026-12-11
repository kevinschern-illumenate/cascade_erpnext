"""Write the iPoint plan into a site, or check it without writing (dry run).

From a shell on the bench:

    bench --site <site> execute cascade_integration.ipoint.load.run \\
        --kwargs "{'source': '/path/ipoint_extract.zip', 'stages': 'catalog', 'dry_run': 1}"

On Frappe Cloud (no shell), use the **CI Import Run** form: attach the zip, tick the stages,
leave Dry Run on for the first pass, and press Start.

Stages: ``catalog`` (phases, units, brands, item groups, suppliers, items, prices, packages),
``customers`` (customers, addresses, contacts), ``projects``, ``invoices`` (legacy invoices).
Run them in that order. Every record carries its iPoint ID (``ci_source_id`` / ``source_id``),
so a second run updates what the first one made instead of duplicating it.
"""

from __future__ import annotations

import os
import shutil
import time
import traceback
from collections import defaultdict

import frappe
from frappe.utils import now_datetime

from cascade_integration.ipoint import SOURCE_SYSTEM
from cascade_integration.ipoint.catalog import BUYING, LABOR_GROUP, SELLING, plan_catalog
from cascade_integration.ipoint.history import plan_history
from cascade_integration.ipoint.report import Exceptions, write_report
from cascade_integration.ipoint.source import Source

STAGES = ("catalog", "customers", "projects", "invoices")


def _stages(stages) -> tuple[str, ...]:
	if isinstance(stages, str):
		stages = [s.strip() for s in stages.split(",")]
	stages = tuple(s for s in STAGES if s in set(stages or ()))
	if not stages:
		frappe.throw(f"Choose at least one stage: {', '.join(STAGES)}")
	return stages


def run(
	source: str,
	stages="catalog",
	dry_run=1,
	report_dir: str | None = None,
	commit_every: int = 200,
	log=None,
) -> dict:
	"""Plan (and unless ``dry_run``, write) the chosen stages. Returns the summary dict."""
	stages = _stages(stages)
	dry_run = bool(int(dry_run))
	log = log or (lambda msg: print(msg, flush=True))
	started = now_datetime()
	src = Source(source)
	log(f"Planning {', '.join(stages)} from {os.path.basename(source)}")
	taken = set(frappe.get_all("Item", filters={"ci_source_system": ["!=", SOURCE_SYSTEM]}, pluck="name"))
	catalog = plan_catalog(src, taken_names=taken)
	ex = Exceptions()
	ex.rows += catalog.exceptions.rows if "catalog" in stages else []
	history = None
	if set(stages) & {"customers", "projects", "invoices"}:
		history = plan_history(src, catalog.code_by_id, stages)
		ex.rows += history.exceptions.rows

	writer = Writer(dry_run=dry_run, exceptions=ex, commit_every=commit_every, log=log)
	try:
		if "catalog" in stages:
			writer.catalog(catalog)
		if "customers" in stages:
			writer.customers(history)
		if "projects" in stages:
			writer.projects(history)
		if "invoices" in stages:
			writer.invoices(history, catalog)
		if not dry_run:
			frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		raise

	summary = {
		"source": os.path.basename(source),
		"stages": ", ".join(stages),
		"dry_run": dry_run,
		"started": str(started),
		"finished": str(now_datetime()),
		"records": writer.stats,
		"checks": history.checks if history and "invoices" in stages else {},
	}
	extra = {}
	if "catalog" in stages:
		extra["mapping_categories.csv"] = catalog.category_map
		extra["mapping_phases.csv"] = catalog.phase_map
	if history and "invoices" in stages:
		extra["open_ar.csv"] = history.open_ar
		extra["unapplied_payments.csv"] = history.unapplied_payments
	folder = report_dir or frappe.get_site_path(
		"private", "files", "ipoint_import", started.strftime("%Y%m%d-%H%M%S")
	)
	write_report(folder, summary, ex, extra)
	summary["report_dir"] = folder
	log(f"Report: {folder}")
	return summary


class Writer:
	"""Creates or updates records matched on their iPoint ID, one savepoint per record."""

	def __init__(self, dry_run: bool, exceptions: Exceptions, commit_every: int, log):
		self.dry_run = dry_run
		self.ex = exceptions
		self.commit_every = commit_every
		self.log = log
		self.stats: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
		self._since_commit = 0
		self._meta_fields: dict[str, set[str]] = {}

	# ---- helpers
	def _fields(self, doctype: str) -> set[str]:
		if doctype not in self._meta_fields:
			meta = frappe.get_meta(doctype)
			self._meta_fields[doctype] = {f.fieldname for f in meta.fields} | {"name"}
		return self._meta_fields[doctype]

	def _clean(self, doctype: str, values: dict) -> dict:
		fields = self._fields(doctype)
		return {k: v for k, v in values.items() if k in fields and not k.startswith("_")}

	def _existing(
		self, doctype: str, id_field: str = "ci_source_id", system_field: str = "ci_source_system"
	) -> dict:
		rows = frappe.get_all(doctype, filters={system_field: SOURCE_SYSTEM}, fields=["name", id_field])
		return {r[id_field]: r["name"] for r in rows}

	def _tick(self):
		self._since_commit += 1
		if not self.dry_run and self._since_commit >= self.commit_every:
			frappe.db.commit()
			self._since_commit = 0

	def upsert(
		self, doctype: str, values: dict, existing: dict, source_id: str, label: str, tables=(), stage=""
	):
		"""Insert or update one record. Returns its name (or the planned name in a dry run)."""
		stats = self.stats[doctype]
		stats["planned"] += 1
		values = self._clean(doctype, values)
		name = existing.get(source_id)
		if self.dry_run:
			stats["would update" if name else "would create"] += 1
			return name or values.get("name") or label
		try:
			frappe.db.savepoint("ipoint")
			if name:
				doc = frappe.get_doc(doctype, name)
				for t in tables:
					doc.set(t, [])
				doc.update(values)
				doc.flags.ignore_permissions = True
				doc.save()
				stats["updated"] += 1
			else:
				doc = frappe.get_doc({"doctype": doctype, **values})
				doc.flags.ignore_permissions = True
				doc.insert(set_name=values.get("name"))
				existing[source_id] = doc.name
				stats["created"] += 1
			self._tick()
			return doc.name
		except Exception as e:
			frappe.db.rollback(save_point="ipoint")
			frappe.clear_last_message()
			frappe.message_log.clear() if hasattr(frappe, "message_log") and isinstance(
				frappe.message_log, list
			) else None
			stats["failed"] += 1
			msg = str(e) or e.__class__.__name__
			self.ex.add(stage or doctype, "skipped", f"{doctype} failed", source_id, label, msg[:500])
			if stats["failed"] <= 3:
				self.log(f"{doctype} {label}: {msg}\n{traceback.format_exc(limit=3)}")
			return None

	def ensure(self, doctype: str, name: str, values: dict):
		self.stats[doctype]["planned"] += 1
		if frappe.db.exists(doctype, name):
			self.stats[doctype]["unchanged"] += 1
			return
		if self.dry_run:
			self.stats[doctype]["would create"] += 1
			return
		frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)
		self.stats[doctype]["created"] += 1

	def _progress(self, doctype: str, i: int, total: int, t0: float):
		if i and i % 1000 == 0:
			self.log(f"  {doctype}: {i}/{total} ({time.time() - t0:.0f}s)")

	# ---- catalog
	def catalog(self, plan):
		self.log(f"Catalog: {plan.counts()}")
		for u in plan.uoms:
			self.ensure("UOM", u, {"uom_name": u, "must_be_whole_number": int(u not in ("Foot", "Hour"))})
		root = frappe.db.get_value(
			"Item Group", {"is_group": 1, "parent_item_group": ["in", ("", None)]}, "name"
		)
		for g in plan.item_groups:
			parent = g["parent_item_group"] or root
			is_group = (
				1
				if g["item_group_name"] in {x["parent_item_group"] for x in plan.item_groups}
				else g["is_group"]
			)
			self.ensure(
				"Item Group", g["item_group_name"], {**g, "parent_item_group": parent, "is_group": is_group}
			)
		for b in plan.brands:
			self.ensure("Brand", b, {"brand": b})
		currency = _currency()
		self.ensure("Price List", SELLING, {"price_list_name": SELLING, "selling": 1, "currency": currency})
		self.ensure("Price List", BUYING, {"price_list_name": BUYING, "buying": 1, "currency": currency})
		supplier_group = frappe.db.get_single_value(
			"Buying Settings", "supplier_group"
		) or frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
		existing = self._existing("Supplier")
		for s in plan.suppliers:
			self.upsert(
				"Supplier",
				{
					**s,
					"supplier_group": supplier_group,
					"ci_source_system": SOURCE_SYSTEM,
					"ci_source_id": s["source_id"],
					"ci_quickbooks_id": s.get("quickbooks_id") or None,
				},
				existing,
				s["source_id"],
				s["supplier_name"],
				stage="catalog",
			)

		self._phases(plan)  # items' default tasks link to phases; labor items are set again below
		existing = self._existing("Item")
		t0 = time.time()
		for i, item in enumerate(plan.items):
			self._progress("Item", i, len(plan.items), t0)
			values = dict(item)
			supplier = values.pop("supplier", None)
			values.pop("prices", None)
			values["supplier_items"] = [{"supplier": supplier}] if supplier else []
			if item["ci_source_id"] in existing:
				values.pop("item_code", None)
				values.pop("valuation_rate", None)
			self.upsert(
				"Item",
				values,
				existing,
				item["ci_source_id"],
				item["item_code"],
				tables=("ci_default_labor", "supplier_items"),
				stage="catalog",
			)
		self._prices(plan)
		self._phases(plan)
		existing = self._existing("CI Package", "source_id", "source_system")
		t0 = time.time()
		for i, pkg in enumerate(plan.packages):
			self._progress("CI Package", i, len(plan.packages), t0)
			values = dict(pkg)
			if pkg["source_id"] in existing:
				values.pop("package_name", None)
			self.upsert(
				"CI Package",
				values,
				existing,
				pkg["source_id"],
				pkg["package_name"],
				tables=("components", "labor"),
				stage="catalog",
			)

	def _prices(self, plan):
		current = {
			(r.item_code, r.price_list): (r.name, r.price_list_rate)
			for r in frappe.get_all(
				"Item Price",
				filters={"price_list": ["in", (SELLING, BUYING)]},
				fields=["name", "item_code", "price_list", "price_list_rate"],
			)
		}
		stats = self.stats["Item Price"]
		made = set(frappe.get_all("Item", filters={"ci_source_system": SOURCE_SYSTEM}, pluck="name"))
		for item in plan.items:
			for price_list, rate in item["prices"].items():
				stats["planned"] += 1
				have = current.get((item["item_code"], price_list))
				if have and abs((have[1] or 0) - rate) < 0.0001:
					stats["unchanged"] += 1
					continue
				if self.dry_run:
					stats["would update" if have else "would create"] += 1
					continue
				if item["item_code"] not in made:
					stats["failed"] += 1
					continue
				if have:
					frappe.db.set_value("Item Price", have[0], "price_list_rate", rate)
					stats["updated"] += 1
				else:
					frappe.get_doc(
						{
							"doctype": "Item Price",
							"item_code": item["item_code"],
							"price_list": price_list,
							"price_list_rate": rate,
						}
					).insert(ignore_permissions=True)
					stats["created"] += 1
				self._tick()

	def _phases(self, plan):
		first_pass = "CI Phase" not in self.stats
		for p in plan.phases:
			name = p["phase_name"]
			stats = self.stats["CI Phase"]
			if first_pass:
				self.ensure("Activity Type", name, {"activity_type": name})
				stats["planned"] += 1
			exists = frappe.db.exists("CI Phase", name)
			if self.dry_run:
				if first_pass:
					stats["would update" if exists else "would create"] += 1
				continue
			doc = frappe.get_doc("CI Phase", name) if exists else frappe.new_doc("CI Phase")
			doc.update(self._clean("CI Phase", p))
			if p.get("labor_item") and not frappe.db.exists("Item", p["labor_item"]):
				doc.labor_item = None
			doc.save(ignore_permissions=True) if exists else doc.insert(ignore_permissions=True)
			if first_pass:
				stats["updated" if exists else "created"] += 1

	# ---- history
	def customers(self, plan):
		self.log(f"Customers: {plan.counts()}")
		group = frappe.db.get_single_value("Selling Settings", "customer_group") or frappe.db.get_value(
			"Customer Group", {"is_group": 0}, "name"
		)
		territory = frappe.db.get_single_value("Selling Settings", "territory") or frappe.db.get_value(
			"Territory", {"is_group": 0}, "name"
		)
		existing = self._existing("Customer")
		self.customer_names = {}
		t0 = time.time()
		for i, c in enumerate(plan.customers):
			self._progress("Customer", i, len(plan.customers), t0)
			values = {**c, "customer_group": group, "territory": territory}
			if c["ci_source_id"] in existing:
				values.pop("customer_name", None)
			name = self.upsert(
				"Customer", values, existing, c["ci_source_id"], c["customer_name"], stage="customers"
			)
			self.customer_names[c["customer_name"]] = name
		for doctype, rows in (("Address", plan.addresses), ("Contact", plan.contacts)):
			existing = self._existing(doctype)
			t0 = time.time()
			for i, row in enumerate(rows):
				self._progress(doctype, i, len(rows), t0)
				values = dict(row)
				customer = self._customer(values.pop("customer"))
				if not customer and not self.dry_run:
					self.ex.add(
						"customers", "skipped", f"{doctype} customer not imported", row["ci_source_id"], ""
					)
					continue
				values["links"] = [{"link_doctype": "Customer", "link_name": customer}]
				tables = ("links", "email_ids", "phone_nos") if doctype == "Contact" else ("links",)
				self.upsert(
					doctype,
					values,
					existing,
					row["ci_source_id"],
					row.get("address_title") or row.get("first_name"),
					tables=tables,
					stage="customers",
				)
		if not self.dry_run:
			self._primary_links()

	def _customer(self, planned_name):
		if not planned_name:
			return None
		if self.dry_run:
			return planned_name
		cache = getattr(self, "customer_names", None)
		if cache is None:
			cache = self.customer_names = {}
		if planned_name not in cache:
			cache[planned_name] = frappe.db.get_value(
				"Customer", {"customer_name": planned_name, "ci_source_system": SOURCE_SYSTEM}, "name"
			)
		return cache[planned_name]

	def _primary_links(self):
		"""Point each customer at its primary address and contact."""
		for row in frappe.db.sql(
			"""select dl.link_name customer, a.name address from `tabAddress` a
			join `tabDynamic Link` dl on dl.parent = a.name and dl.parenttype = 'Address' and dl.link_doctype = 'Customer'
			where a.ci_source_system = %s and a.is_primary_address = 1""",
			SOURCE_SYSTEM,
			as_dict=True,
		):
			frappe.db.set_value(
				"Customer", row.customer, "customer_primary_address", row.address, update_modified=False
			)
		for row in frappe.db.sql(
			"""select dl.link_name customer, min(c.name) contact from `tabContact` c
			join `tabDynamic Link` dl on dl.parent = c.name and dl.parenttype = 'Contact' and dl.link_doctype = 'Customer'
			where c.ci_source_system = %s and c.is_primary_contact = 1 group by dl.link_name""",
			SOURCE_SYSTEM,
			as_dict=True,
		):
			frappe.db.set_value(
				"Customer", row.customer, "customer_primary_contact", row.contact, update_modified=False
			)

	def projects(self, plan):
		self.log(f"Projects: {len(plan.projects)}")
		company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
		existing = self._existing("Project")
		t0 = time.time()
		for i, p in enumerate(plan.projects):
			self._progress("Project", i, len(plan.projects), t0)
			values = {**p, "company": company, "customer": self._customer(p["customer"])}
			self.upsert("Project", values, existing, p["ci_source_id"], p["project_name"], stage="projects")

	def invoices(self, plan, catalog):
		self.log(f"Invoices: {len(plan.invoices)}")
		existing = self._existing("CI Legacy Invoice")
		projects = (
			{}
			if self.dry_run
			else {
				r.project_name: r.name
				for r in frappe.get_all(
					"Project", filters={"ci_source_system": SOURCE_SYSTEM}, fields=["name", "project_name"]
				)
			}
		)
		items = (
			set()
			if self.dry_run
			else set(frappe.get_all("Item", filters={"ci_source_system": SOURCE_SYSTEM}, pluck="name"))
		)
		t0 = time.time()
		for i, inv in enumerate(plan.invoices):
			self._progress("CI Legacy Invoice", i, len(plan.invoices), t0)
			values = dict(inv)
			if not self.dry_run:
				values["customer"] = self._customer(inv["customer"])
				values["project"] = projects.get(inv["project"]) if inv["project"] else None
				values["lines"] = [
					{**li, "item_code": li["item_code"] if li["item_code"] in items else None}
					for li in inv["lines"]
				]
			if inv["ci_source_id"] in existing:
				values.pop("name", None)
			self.upsert(
				"CI Legacy Invoice",
				values,
				existing,
				inv["ci_source_id"],
				inv["name"],
				tables=("lines", "payments"),
				stage="invoices",
			)


def _currency():
	company = frappe.defaults.get_global_default("company")
	return frappe.db.get_value("Company", company, "default_currency") or "USD"


# ---- CI Import Run (desk) ----------------------------------------------------------------


@frappe.whitelist()
def start(run: str):
	doc = frappe.get_doc("CI Import Run", run)
	doc.check_permission("write")
	if doc.status in ("Queued", "Running"):
		frappe.throw("This run has already started.")
	doc.db_set({"status": "Queued", "log": "", "summary": "", "report_file": None})
	frappe.enqueue(
		"cascade_integration.ipoint.load.run_job",
		queue="long",
		timeout=4 * 3600,
		run_name=run,
		enqueue_after_commit=True,
	)
	return "Queued"


def run_job(run_name: str):
	doc = frappe.get_doc("CI Import Run", run_name)
	lines: list[str] = []

	def log(msg):
		lines.append(str(msg))
		frappe.db.set_value("CI Import Run", run_name, "log", "\n".join(lines[-400:]), update_modified=False)
		frappe.db.commit()

	doc.db_set({"status": "Running", "started": now_datetime()}, commit=True)
	stages = [s for s in STAGES if doc.get(f"import_{s}")]
	try:
		path = frappe.get_doc("File", {"file_url": doc.source_file}).get_full_path()
		summary = run(path, stages=stages, dry_run=doc.dry_run, log=log)
		folder = summary["report_dir"]
		archive = shutil.make_archive(folder, "zip", folder)
		with open(archive, "rb") as f:
			file_doc = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": f"{run_name}-report.zip",
					"attached_to_doctype": "CI Import Run",
					"attached_to_name": run_name,
					"is_private": 1,
					"content": f.read(),
				}
			).insert(ignore_permissions=True)
		with open(os.path.join(folder, "summary.md")) as f:
			md = f.read()
		doc.db_set(
			{
				"status": "Completed",
				"finished": now_datetime(),
				"summary": md,
				"report_file": file_doc.file_url,
			},
			commit=True,
		)
	except Exception:
		frappe.db.rollback()
		log(traceback.format_exc())
		doc.db_set({"status": "Failed", "finished": now_datetime()}, commit=True)
