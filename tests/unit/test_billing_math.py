"""Pay application arithmetic, without a Frappe site: python -m unittest discover -s tests/unit"""

import importlib.util
import sys
import unittest
from pathlib import Path

_PATH = (
	Path(__file__).resolve().parents[2] / "cascade_integration" / "cascade_integration" / "billing_math.py"
)
_spec = importlib.util.spec_from_file_location("billing_math", _PATH)
bm = importlib.util.module_from_spec(_spec)
sys.modules["billing_math"] = bm
_spec.loader.exec_module(bm)

SO_ROWS = [
	{"system": "Audio", "line_type": "Material", "amount": 10000},
	{"system": "Audio", "line_type": "Labor", "amount": 4000},
	{"system": "Network", "line_type": "Material", "amount": 6000},
	# Added by CO-1 (+2,000 audio material, +500 audio labor)
	{"system": "Audio", "line_type": "Material", "amount": 2000},
	{"system": "Audio", "line_type": "Labor", "amount": 500},
]
CO1 = {
	"name": "CO-1",
	"title": "Patio speakers",
	"billable": 1,
	"price_change": 2500,
	"items": [
		{"system": "Audio", "line_type": "Material", "amount": 2000},
		{"system": "Audio", "line_type": "Labor", "amount": 500},
	],
}
CO2 = {
	"name": "CO-2",
	"title": "Delete office AP",
	"billable": 1,
	"price_change": -1000,
	"items": [{"system": "Network", "line_type": "Material", "amount": -1000}],
}
FREE = {"name": "CO-3", "title": "Our error", "billable": 0, "price_change": 0, "items": []}


class TestScheduleOfValues(unittest.TestCase):
	def test_original_lines_exclude_change_orders(self):
		rows = [*SO_ROWS, {"system": "Network", "line_type": "Material", "amount": -1000}]
		lines = bm.build_sov(rows, [CO1, CO2, FREE], {"Audio": 1, "Network": 3})
		values = {line["description"]: line["scheduled_value"] for line in lines}
		self.assertEqual(values["Audio - Equipment and Materials"], 10000)
		self.assertEqual(values["Audio - Labor"], 4000)
		self.assertEqual(values["Network - Equipment and Materials"], 6000)
		self.assertEqual(values["Change Order CO-1: Patio speakers"], 2500)
		self.assertEqual(values["Change Order CO-2: Delete office AP"], -1000)
		self.assertNotIn("Change Order CO-3: Our error", values)
		self.assertEqual([line["line_no"] for line in lines], [1, 2, 3, 4, 5])
		self.assertEqual(sum(values.values()), sum(r["amount"] for r in rows))


class TestApplications(unittest.TestCase):
	def test_no_retainage_on_deductive_change_orders(self):
		lines = bm.carry_forward(bm.build_sov(SO_ROWS, [CO1, CO2]), [])
		bm.set_percent(lines[0], 50)
		bm.set_percent(lines[-1], 100)  # CO-2 credited in full
		s = bm.compute(lines, 10)
		self.assertEqual(lines[-1]["retainage"], 0)
		self.assertEqual(s["total_retainage"], 500)
		self.assertEqual(s["total_completed_stored"], 4000)
		self.assertEqual(s["current_payment_due"], 3500)

	def first_app(self):
		lines = bm.carry_forward(bm.build_sov(SO_ROWS, [CO1]), [])
		bm.set_percent(lines[0], 50)  # Audio material: 5,000
		lines[2]["materials_stored"] = 1500  # Network gear on site
		summary = bm.compute(lines, 10)
		return lines, summary

	def test_first_application(self):
		lines, s = self.first_app()
		self.assertEqual(s["original_contract_sum"], 20000)
		self.assertEqual(s["net_change_orders"], 2500)
		self.assertEqual(s["contract_sum_to_date"], 22500)
		self.assertEqual(s["total_completed_stored"], 6500)
		self.assertEqual(s["retainage_completed"], 500)
		self.assertEqual(s["retainage_stored"], 150)
		self.assertEqual(s["total_earned_less_retainage"], 5850)
		self.assertEqual(s["current_payment_due"], 5850)
		self.assertEqual(s["balance_to_finish"], 22500 - 5850)
		self.assertEqual(s["co_additions_this"], 2500)
		self.assertEqual(s["gross_this_period"] - s["retainage_this_period"], s["current_payment_due"])
		self.assertEqual(lines[0]["percent_complete"], 50)

	def test_second_application_installs_stored_material(self):
		prev_lines, prev = self.first_app()
		lines = bm.carry_forward(bm.build_sov(SO_ROWS, [CO1]), prev_lines)
		self.assertEqual(lines[0]["from_previous"], 5000)
		self.assertEqual(lines[2]["materials_stored"], 1500)
		# Stored gear gets installed: it moves from stored to work this period.
		lines[2]["materials_stored"] = 0
		lines[2]["this_period"] = 1500
		bm.set_percent(lines[3], 100)  # CO-1 done
		s = bm.compute(lines, 10, previous=prev, previous_line_keys={p["line_key"] for p in prev_lines})
		self.assertEqual(lines[2]["billed_this_period"], 0)
		self.assertEqual(s["total_completed_stored"], 9000)
		self.assertEqual(s["less_previous_certificates"], 5850)
		self.assertEqual(s["current_payment_due"], 8100 - 5850)
		self.assertEqual(s["gross_this_period"] - s["retainage_this_period"], s["current_payment_due"])
		self.assertEqual(s["co_additions_previous"], 2500)
		self.assertEqual(s["co_additions_this"], 0)

	def test_release_retainage(self):
		prev_lines, prev = self.first_app()
		lines = bm.carry_forward(bm.build_sov(SO_ROWS, [CO1]), prev_lines)
		s = bm.compute(lines, 10, release_retainage=True, previous=prev)
		self.assertEqual(s["total_retainage"], 0)
		self.assertEqual(s["current_payment_due"], 650)
		self.assertEqual(s["retainage_this_period"], -650)


if __name__ == "__main__":
	unittest.main()
