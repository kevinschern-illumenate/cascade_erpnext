# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""The full demo: every job builds at its stage and the numbers hang together."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from cascade_integration.api import billing
from cascade_integration.demo import scenarios


class TestDemoScenarios(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.jobs = scenarios.run(commit=False)

	def test_quote_stage(self):
		quote = frappe.get_doc("Quotation", self.jobs["alvarez"]["quotation"])
		self.assertEqual(quote.docstatus, 0)
		self.assertTrue(any(r.is_alternative for r in quote.items) or len(quote.items) > 50)
		self.assertTrue(quote.ci_tasks)

	def test_won_stage_has_open_tasks_and_a_pending_change(self):
		kim = self.jobs["kim"]
		self.assertEqual(frappe.db.count("Task", {"project": kim["project"], "status": "Completed"}), 0)
		co = frappe.get_doc("CI Change Order", kim["pending_change_order"])
		self.assertEqual((co.docstatus, co.status), (0, "Sent"))
		self.assertGreater(co.price_change, 0)

	def test_commercial_job_billing(self):
		job = self.jobs["lakeview"]
		fin = billing.job_financials(job["project"])
		self.assertEqual(len(job["applications"]), 2)
		self.assertGreater(fin["received"], 0)
		self.assertGreater(fin["outstanding"], 0)
		self.assertGreater(fin["retainage_held"], 0)
		self.assertGreater(fin["labor_cost"], 0)
		self.assertGreater(fin["logged_hours"], 0)

	def test_finished_job_is_billed_paid_and_closed(self):
		job = self.jobs["nguyen"]
		fin = billing.job_financials(job["project"])
		self.assertEqual(frappe.db.get_value("Project", job["project"], "status"), "Completed")
		self.assertAlmostEqual(fin["billed"], fin["revised_contract"], 2)
		self.assertAlmostEqual(fin["received"], fin["billed"], 2)
		self.assertEqual(flt(fin["retainage_held"]), 0)
		self.assertEqual(flt(fin["outstanding"]), 0)
		self.assertGreater(fin["cost_to_date"], 0)
