# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Change orders and pay applications on the won demo job."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from cascade_integration.api import billing
from cascade_integration.demo import billing as billing_demo
from cascade_integration.demo import load


class TestBillingFlow(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.job = load.win_quote(commit=False)
		cls.so = cls.job["sales_order"]
		cls.contract_before = flt(frappe.db.get_value("Sales Order", cls.so, "net_total"))
		cls.demo = billing_demo.run(cls.so, commit=False)

	def test_change_orders_update_the_order_and_tasks(self):
		cos = frappe.get_all(
			"CI Change Order",
			filters={"sales_order": self.so},
			fields=["name", "status", "reason", "billable", "price_change", "docstatus"],
		)
		self.assertEqual(len(cos), 3)
		self.assertTrue(all(c.status == "Approved" and c.docstatus == 1 for c in cos))
		internal = next(c for c in cos if c.reason == "Internal Error")
		self.assertEqual(internal.billable, 0)
		self.assertEqual(internal.price_change, 0)

		so = frappe.get_doc("Sales Order", self.so)
		net_change = sum(flt(c.price_change) for c in cos)
		self.assertAlmostEqual(flt(so.net_total), self.contract_before + net_change, 2)
		# Rows added by a change order are tagged; no-charge rows have no price.
		tagged = [r for r in so.items if r.ci_change_order]
		self.assertTrue(tagged)
		self.assertTrue(all(r.rate == 0 for r in tagged if r.ci_change_order == internal.name))
		# The removed access point's open tasks were cancelled, and the new tasks were made.
		self.assertTrue(frappe.db.count("Task", {"project": so.project, "status": "Cancelled"}))
		self.assertTrue(frappe.db.count("Task", {"project": so.project, "ci_change_order": internal.name}))

	def test_pay_application_math_and_accounting(self):
		first, second = (frappe.get_doc("CI Pay Application", n) for n in self.demo["applications"])
		so_total = flt(frappe.db.get_value("Sales Order", self.so, "net_total"))
		self.assertAlmostEqual(first.contract_sum_to_date, so_total, 2)
		self.assertAlmostEqual(sum(r.scheduled_value for r in first.lines), so_total, 2)
		self.assertTrue(any(r.change_order for r in first.lines))
		self.assertAlmostEqual(
			first.current_payment_due, first.gross_this_period - first.retainage_this_period, 2
		)
		# Retainage is held on every line except deductive change orders.
		held_on = sum(r.total_completed for r in first.lines if r.scheduled_value >= 0)
		self.assertAlmostEqual(first.total_retainage, held_on * 0.10, 1)

		si = frappe.get_doc("Sales Invoice", first.sales_invoice)
		self.assertEqual(si.docstatus, 1)
		self.assertAlmostEqual(si.grand_total, first.gross_this_period, 2)
		self.assertAlmostEqual(si.outstanding_amount, first.current_payment_due, 2)
		account = billing.retainage_account(first.company)
		held = frappe.db.get_value(
			"GL Entry",
			{"voucher_no": first.retainage_entry, "account": account, "is_cancelled": 0},
			"debit",
		)
		self.assertAlmostEqual(flt(held), first.total_retainage, 2)

		# The second application carries the first forward.
		self.assertEqual(second.application_no, 2)
		self.assertAlmostEqual(second.less_previous_certificates, first.total_earned_less_retainage, 2)
		by_key = {r.line_key: r for r in first.lines}
		for row in second.lines:
			prev = by_key[row.line_key]
			self.assertAlmostEqual(row.from_previous, prev.from_previous + prev.this_period, 2)

		fin = billing.job_financials(self.job["project"])
		self.assertAlmostEqual(fin["revised_contract"], so_total, 2)
		self.assertAlmostEqual(fin["retainage_held"], first.total_retainage, 2)
		self.assertAlmostEqual(fin["billed"], si.grand_total, 2)
