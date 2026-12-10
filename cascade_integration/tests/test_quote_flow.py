# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""End to end on a site: demo data, package expansion into a quotation, copy and remove."""

import frappe
from frappe.tests import IntegrationTestCase

from cascade_integration.api import packages
from cascade_integration.api.quotation import quote_summary
from cascade_integration.demo import load


class TestQuoteFlow(IntegrationTestCase):
	"""Lives outside a doctype folder so ERPNext's test records are not generated: the demo
	loader makes every record it needs."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.quotation = load.run(make_quote=True, commit=False)

	def test_package_summary(self):
		pkg = frappe.get_doc("CI Package", "Ceiling Speaker Pair")
		self.assertEqual(pkg.total_labor_hours, 1.6)
		self.assertGreater(pkg.estimated_sell, pkg.estimated_cost)

	def test_demo_quote_has_rooms_systems_and_labor(self):
		doc = frappe.get_doc("Quotation", self.quotation)
		self.assertTrue(all(row.ci_location for row in doc.items))
		self.assertTrue(all(row.ci_system for row in doc.items))
		labor = [row for row in doc.items if row.ci_line_type == "Labor"]
		self.assertTrue(labor and all(row.ci_phase and row.uom == "Hour" for row in labor))
		self.assertAlmostEqual(doc.ci_labor_hours, sum(row.qty for row in labor if not row.is_alternative), 2)
		self.assertGreater(doc.ci_margin_pct, 0)
		alternatives = [row for row in doc.items if row.is_alternative]
		self.assertTrue(alternatives)
		self.assertEqual(doc.total, sum(row.amount for row in doc.items if not row.is_alternative))
		summary = quote_summary(doc.name)
		self.assertAlmostEqual(sum(g["sell"] for g in summary["location"]), doc.total, 2)

	def test_add_copy_and_remove(self):
		doc = frappe.get_doc("Quotation", self.quotation)
		kitchen = next(r.ci_location for r in doc.items if r.ci_location.endswith("Kitchen"))
		office = next(r.ci_location for r in doc.items if r.ci_location.endswith("Office"))
		before = len(doc.items)

		result = packages.add_package(doc.name, "Wireless Access Point", kitchen, units=2)
		doc.reload()
		added = [r for r in doc.items if r.ci_package_instance == result["instance"]]
		self.assertEqual(len(added), result["lines"])
		self.assertEqual(next(r.qty for r in added if r.item_code == "DEMO-WAP-6E"), 2)

		kitchen_lines = len([r for r in doc.items if r.ci_location == kitchen])
		copied = packages.copy_room(doc.name, kitchen, [office])
		self.assertEqual(copied, kitchen_lines)

		packages.remove_package_instance(doc.name, result["instance"])
		doc.reload()
		self.assertFalse([r for r in doc.items if r.ci_package_instance == result["instance"]])
		self.assertEqual(len(doc.items), before + copied)

	def test_job_tasks_follow_the_quote_into_a_project(self):
		from erpnext.selling.doctype.quotation.quotation import make_sales_order

		from cascade_integration.api.job import create_job_tasks

		quote = frappe.get_doc("Quotation", self.quotation)
		labor = sum(r.qty for r in quote.items if r.ci_line_type == "Labor" and not r.is_alternative)
		self.assertTrue(quote.ci_tasks)
		self.assertAlmostEqual(sum(t.hours for t in quote.ci_tasks), labor, 1)

		quote.submit()
		so = make_sales_order(quote.name)
		so.delivery_date = frappe.utils.add_days(frappe.utils.nowdate(), 60)
		for row in so.items:
			row.delivery_date = so.delivery_date
		so.insert()
		self.assertEqual(len(so.ci_tasks), len(quote.ci_tasks))
		self.assertEqual(so.ci_site, quote.ci_site)
		so.submit()

		result = create_job_tasks(so.name)
		self.assertEqual(result["created"], len(so.ci_tasks))
		tasks = frappe.get_all(
			"Task",
			filters={"project": result["project"]},
			fields=["expected_time", "ci_phase", "ci_location"],
		)
		self.assertEqual(len(tasks), len(so.ci_tasks))
		self.assertAlmostEqual(sum(t.expected_time for t in tasks), labor, 1)
		self.assertTrue(all(t.ci_phase and t.ci_location for t in tasks))
		self.assertTrue(frappe.db.exists("Kanban Board", result["board"]))
		self.assertEqual(create_job_tasks(so.name)["created"], 0)  # running again adds nothing

		# The technician app on the same job
		from cascade_integration.api import tech

		dash = tech.project_dashboard(result["project"])
		self.assertEqual(dash["totals"]["tasks"], len(tasks))
		self.assertTrue(dash["phases"] and dash["equipment"])
		item_keys = {k for room in dash["equipment"] for i in room["items"] for k in i}
		self.assertFalse(
			item_keys & {"rate", "amount", "price_list_rate", "ci_unit_cost"}
		)  # no prices in the field
		first = dash["phases"][0]["tasks_list"][0]["name"]
		tech.assign_to_me(first)
		self.assertIn(first, [t["name"] for t in tech.home()["my_tasks"]])
		tech.log_time(first, 0.5, "pulled wire")
		tech.log_time(first, 0.25)  # back to back logs must not overlap
		tech.add_note(first, "All labeled")
		tech.set_status(first, "Completed")
		detail = tech.task_detail(first)
		self.assertEqual(detail["status"], "Completed")
		self.assertAlmostEqual(detail["actual"], 0.75, 2)
		self.assertEqual(detail["comments"][0]["text"], "All labeled")

	def test_nested_package_cycle_is_refused(self):
		pkg = frappe.get_doc("CI Package", "TV Location")
		pkg.append("components", {"component_type": "Package", "package": "Media Room", "qty": 1})
		self.assertRaises(frappe.ValidationError, pkg.save)
