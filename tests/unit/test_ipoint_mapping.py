"""iPoint mapping rules on a tiny made-up extract (no site, no real data)."""

import os
import tempfile
import unittest
import zipfile

from cascade_integration.ipoint import clean
from cascade_integration.ipoint.catalog import plan_catalog, system_for
from cascade_integration.ipoint.history import plan_history
from cascade_integration.ipoint.prepare import prepare
from cascade_integration.ipoint.source import Source
from cascade_integration.ipoint.testing import build_extract


class TestClean(unittest.TestCase):
	def test_text_and_numbers(self):
		self.assertEqual(clean.text("﻿ Not\nSubmitted "), "Not Submitted")
		self.assertEqual(clean.num(".5"), 0.5)
		self.assertEqual(clean.num("1,250.00"), 1250.0)
		self.assertEqual(clean.num("?", None), None)
		self.assertEqual(clean.date("5/12/2015 2:25:48 PM"), "2015-05-12")
		self.assertEqual(clean.uom("EA"), ("Nos", True))
		self.assertEqual(clean.uom("45.50"), ("Nos", False))
		self.assertEqual(clean.state("W"), "WA")
		self.assertEqual(clean.country("bry"), ("United States", False))
		self.assertIsNone(clean.email("jeff jtoll@ncelec.com"))
		self.assertIsNone(clean.email("debbieh@yiscapital..com"))
		self.assertEqual(clean.email("(msabtahi@gmail.com"), "msabtahi@gmail.com")
		self.assertEqual(clean.phone("(861) 311-3133 x20"), "(861) 311-3133")
		self.assertIsNone(clean.phone("https://app.example.com/b/form?EQBCT=7ea3012e0c8d413e"))

	def test_unique_names_ignore_case(self):
		names = clean.UniqueNames()
		self.assertEqual(names.take("MA-600"), "MA-600")
		self.assertEqual(names.take("ma-600", suffix="Old dimmer"), "ma-600 (Old dimmer)")
		self.assertEqual(names.take("MA-600"), "MA-600 (2)")

	def test_system_rules(self):
		self.assertEqual(system_for("Cameras & Surveillance"), "Surveillance")
		self.assertEqual(system_for("20a circuits"), "Electrical")
		self.assertEqual(system_for("Speakers | Architectural"), "Audio")
		self.assertEqual(system_for("dimmers and switches", "", "Lutron dimmer"), "Lighting Control")


class TestPlans(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.tmp = tempfile.TemporaryDirectory()
		build_extract(cls.tmp.name)
		cls.src = Source(cls.tmp.name)
		cls.catalog = plan_catalog(cls.src)
		cls.history = plan_history(cls.src, cls.catalog.code_by_id)

	@classmethod
	def tearDownClass(cls):
		cls.tmp.cleanup()

	def kinds(self, plan):
		return {r["kind"] for r in plan.exceptions.rows}

	def test_phases_from_labor_rates(self):
		phases = {p["phase_name"]: p for p in self.catalog.phases}
		self.assertEqual(set(phases), {"LV Trim", "Residential Elec Prewire"})
		self.assertEqual(phases["LV Trim"]["labor_item"], "LV Trim")
		self.assertEqual(phases["LV Trim"]["cost_per_hour"], 75)
		self.assertEqual(phases["Residential Elec Prewire"]["requires_license"], 1)
		self.assertEqual(phases["LV Trim"]["requires_license"], 0)

	def test_items(self):
		items = {i["ci_source_id"]: i for i in self.catalog.items}
		self.assertEqual(len(items), 8)  # the second TV row shares an id_Serial and is dropped
		self.assertIn("duplicate id_Serial", self.kinds(self.catalog))
		self.assertEqual(items["DIM"]["item_code"], "MA-600")
		self.assertEqual(items["DIMDUP"]["item_code"], "ma-600 (Lutron dimmer old)")
		self.assertEqual(
			items["DIM"]["ci_default_labor"],
			[{"task": "", "phase": "LV Trim", "hours": 0.25, "skill": "Technician"}],
		)
		self.assertEqual(items["DIM"]["ci_system"], "Lighting Control")
		self.assertEqual(items["DIM"]["prices"], {"Standard Selling": 10.0, "Standard Buying": 6.0})
		self.assertEqual(items["DIM"]["supplier"], "Snap One")
		self.assertEqual(items["WIRE"]["stock_uom"], "Foot")
		self.assertEqual(items["LAB1"]["item_group"], "Cascade Labor")
		self.assertEqual(items["LAB1"]["is_stock_item"], 0)
		self.assertEqual(items["DIMDUP"]["disabled"], 1)
		self.assertEqual(items["PKG"]["item_group"], "iPoint Packages")

	def test_flagged_package(self):
		pkg = next(p for p in self.catalog.packages if p["source_id"] == "PKG")
		self.assertEqual(pkg["package_name"], "Dimmer Package")
		comps = {c["item"]: c for c in pkg["components"]}
		self.assertEqual(set(comps), {"MA-600", "NM-14/2"})
		self.assertEqual(comps["MA-600"]["use_item_labor"], 1)
		self.assertEqual(comps["MA-600"]["phase"], "LV Trim")
		# labor override on the row: phase and hours = qty x override
		self.assertEqual(comps["NM-14/2"]["phase"], "Residential Elec Prewire")
		self.assertEqual(comps["NM-14/2"]["labor_hours"], 1.0)
		self.assertEqual(comps["NM-14/2"]["use_item_labor"], 0)
		# labor item child -> package labor row; zero-hour marker and deleted child left out
		self.assertEqual(
			pkg["labor"],
			[
				{
					"description": "LV Trim",
					"phase": "LV Trim",
					"hours": 0.5,
					"basis": "Per Package",
					"skill": "Technician",
				}
			],
		)
		self.assertIn("zero-hour labor marker", self.kinds(self.catalog))
		self.assertIn("component item not in items", self.kinds(self.catalog))
		self.assertEqual(pkg["system"], "Lighting Control")

	def test_item_with_accessories(self):
		pkg = next(p for p in self.catalog.packages if p["source_id"] == "TV")
		self.assertEqual(pkg["package_name"], "TV 65 (with accessories)")
		self.assertEqual([c["item"] for c in pkg["components"]], ["TV65", "NM-14/2"])
		self.assertEqual(pkg["components"][1]["optional"], 1)

	def test_customers_and_jobs(self):
		names = sorted(c["customer_name"] for c in self.history.customers)
		self.assertEqual(names, ["Acme Builders", "Acme Builders (C2)"])
		self.assertEqual(len(self.history.customers), 2)  # the job is not a customer
		acme = next(c for c in self.history.customers if c["ci_source_id"] == "C1")
		self.assertEqual(acme["ci_quickbooks_id"], "QB1")
		addr = {a["ci_source_id"]: a for a in self.history.addresses}
		self.assertEqual(set(addr), {"A1", "A2"})
		self.assertEqual(addr["A2"]["customer"], "Acme Builders")
		self.assertEqual(addr["A1"]["state"], "WA")
		self.assertEqual(addr["A1"]["is_primary_address"], 1)
		contacts = {c["ci_source_id"]: c for c in self.history.contacts}
		self.assertEqual(
			[e["email_id"] for e in contacts["C1"]["email_ids"]], ["ap@acme.test", "billing@acme.test"]
		)
		self.assertEqual(contacts["J1"]["first_name"], "Ann")
		self.assertEqual(contacts["J1"]["email_ids"], [])

	def test_projects(self):
		p = self.history.projects[0]
		self.assertEqual(p["project_name"], "501 Smith Residence")
		self.assertEqual(p["customer"], "Acme Builders")
		self.assertEqual(p["status"], "Completed")
		self.assertEqual(p["ci_ipoint_job"], "Smith Residence")

	def test_invoices(self):
		inv = {i["ci_source_id"]: i for i in self.history.invoices}
		self.assertEqual(inv["I1"]["name"], "iP-100")
		self.assertEqual(inv["I2"]["name"], "iP-100 (2)")
		self.assertEqual(inv["I1"]["status"], "Not Submitted")
		self.assertEqual(inv["I1"]["customer"], "Acme Builders")
		self.assertEqual(inv["I1"]["job_name"], "Smith Residence")
		self.assertEqual(inv["I1"]["project"], "501 Smith Residence")  # the job's only project
		self.assertEqual(len(inv["I1"]["lines"]), 1)  # the empty line is left out
		line = inv["I1"]["lines"][0]
		self.assertEqual(
			(line["item_code"], line["qty"], line["amount"]), ("ma-600 (Lutron dimmer old)", 2.0, 120.0)
		)
		self.assertEqual(inv["I1"]["payments"][0]["method"], "Check")
		self.assertEqual(self.history.checks["open invoices"], 1)
		self.assertEqual(self.history.checks["open balance"], 31.4)
		self.assertEqual(self.history.checks["balance on other document types (not AR)"], {"Estimate": 500.0})
		self.assertEqual([p["unapplied"] for p in self.history.unapplied_payments], [50.0])

	def test_prepare_keeps_only_known_columns(self):
		out = os.path.join(self.tmp.name, "upload.zip")
		prepare(self.tmp.name, out, ["catalog"])
		with zipfile.ZipFile(out) as z:
			self.assertIn("items.csv", z.namelist())
			self.assertNotIn("customers.csv", z.namelist())
		again = plan_catalog(Source(out))
		self.assertEqual(again.counts(), self.catalog.counts())


if __name__ == "__main__":
	unittest.main()
