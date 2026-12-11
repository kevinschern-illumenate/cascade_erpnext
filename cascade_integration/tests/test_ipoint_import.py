# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""The iPoint importer on a tiny made-up extract: dry run writes nothing, a real run makes the
records, and a second run updates them instead of copying them."""

import tempfile

import frappe
from frappe.tests import IntegrationTestCase

from cascade_integration.ipoint.load import run
from cascade_integration.ipoint.testing import build_extract

STAGES = "catalog,customers,projects,invoices"


class TestIPointImport(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.tmp = tempfile.TemporaryDirectory()
		build_extract(cls.tmp.name)

	@classmethod
	def tearDownClass(cls):
		cls.tmp.cleanup()
		super().tearDownClass()

	def _run(self, dry_run):
		with tempfile.TemporaryDirectory() as report:
			return run(self.tmp.name, stages=STAGES, dry_run=dry_run, report_dir=report, log=lambda m: None)

	def test_import(self):
		before = frappe.db.count("Item", {"ci_source_system": "iPoint"})
		summary = self._run(dry_run=1)
		item_counts = summary["records"]["Item"]
		self.assertEqual(item_counts["planned"], 8)
		self.assertEqual(item_counts.get("would create", 0) + item_counts.get("would update", 0), 8)
		self.assertEqual(frappe.db.count("Item", {"ci_source_system": "iPoint"}), before)

		summary = self._run(dry_run=0)
		for doctype, counts in summary["records"].items():
			self.assertFalse(counts.get("failed"), f"{doctype}: {counts}")
		item = frappe.get_doc("Item", "MA-600")
		self.assertEqual(item.ci_source_system, "iPoint")
		self.assertEqual(item.ci_default_labor[0].phase, "LV Trim")
		self.assertEqual(frappe.db.get_value("CI Phase", "LV Trim", "labor_item"), "LV Trim")
		self.assertEqual(
			frappe.db.get_value(
				"Item Price", {"item_code": "MA-600", "price_list": "Standard Selling"}, "price_list_rate"
			),
			10,
		)
		pkg = frappe.get_doc("CI Package", "Dimmer Package")
		self.assertEqual(len(pkg.components), 2)
		self.assertEqual(pkg.labor[0].hours, 0.5)
		# 2 x 0.25 h dimmer + 50 ft x 0.02 h override + 0.5 h LV Trim
		self.assertAlmostEqual(pkg.total_labor_hours, 2.0)
		customer = frappe.db.get_value("Customer", {"ci_source_id": "C1"}, "name")
		self.assertTrue(frappe.db.get_value("Customer", customer, "customer_primary_address"))
		project = frappe.db.get_value(
			"Project", {"ci_source_id": "P1"}, ["name", "customer", "ci_ipoint_job"], as_dict=True
		)
		self.assertEqual((project.customer, project.ci_ipoint_job), (customer, "Smith Residence"))
		inv = frappe.get_doc("CI Legacy Invoice", "iP-100")
		self.assertEqual((inv.customer, inv.project, inv.outstanding), (customer, project.name, 31.4))
		self.assertEqual(inv.lines[0].item_code, "ma-600 (Lutron dimmer old)")
		self.assertEqual(inv.payments[0].amount_applied, 100)

		summary = self._run(dry_run=0)
		self.assertEqual(summary["records"]["Item"].get("created", 0), 0)
		self.assertEqual(summary["records"]["Item"]["updated"], 8)
		self.assertEqual(frappe.db.count("CI Legacy Invoice", {"ci_source_system": "iPoint"}), 3)
		self.assertEqual(frappe.db.count("CI Package", {"source_system": "iPoint"}), 2)

	def test_import_run_form(self):
		"""The CI Import Run background job: attached zip in, report attached, status Completed."""
		from cascade_integration.ipoint.load import run_job
		from cascade_integration.ipoint.prepare import prepare

		with tempfile.TemporaryDirectory() as tmp:
			upload = f"{tmp}/ipoint_test.zip"
			prepare(self.tmp.name, upload, ["catalog"])
			with open(upload, "rb") as f:
				file_doc = frappe.get_doc(
					{"doctype": "File", "file_name": "ipoint_test.zip", "is_private": 1, "content": f.read()}
				).insert(ignore_permissions=True)
		doc = frappe.get_doc(
			{"doctype": "CI Import Run", "source_file": file_doc.file_url, "dry_run": 1, "import_catalog": 1}
		).insert(ignore_permissions=True)
		run_job(doc.name)
		doc.reload()
		self.assertEqual(doc.status, "Completed", doc.log)
		self.assertTrue(doc.report_file)
		self.assertIn("dry run", doc.summary)
