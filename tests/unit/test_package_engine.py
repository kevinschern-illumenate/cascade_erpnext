"""Package engine rules, without a Frappe site: python -m unittest discover -s tests/unit"""

import importlib.util
import sys
import unittest
from pathlib import Path

_PATH = (
	Path(__file__).resolve().parents[2] / "cascade_integration" / "cascade_integration" / "package_engine.py"
)
_spec = importlib.util.spec_from_file_location("package_engine", _PATH)
engine = importlib.util.module_from_spec(_spec)
sys.modules["package_engine"] = engine
_spec.loader.exec_module(engine)

ITEMS = {
	"SPK": {"whole_number": True, "system": "Audio", "labor": {"Trim": 0.5}},
	"SPK8": {"whole_number": True, "system": "Audio", "labor": {"Trim": 0.5}},
	"BRKT": {"whole_number": True, "system": "Audio", "labor": {}},
	"WIRE": {"whole_number": False, "system": "Infrastructure", "labor": {}},
	"AMPCH": {"whole_number": True, "system": "Audio", "labor": {"Install": 0.1}},
	"AVR": {"whole_number": True, "system": "Video", "labor": {"Install": 1.0, "Programming": 1.5}},
	"SUB": {"whole_number": True, "system": None, "labor": {}},
}


def speaker_pair(**overrides):
	"""The worked package from the build plan."""
	pkg = {
		"name": "Ceiling Speaker Pair",
		"system": "Audio",
		"components": [
			{"item": "SPK", "qty": 1, "qty_rule": "Per Package", "phase": "Trim", "labor_hours": 0.5},
			{"item": "BRKT", "qty": 2, "qty_rule": "Per Package", "phase": "Pre-wire", "labor_hours": 0.25},
			{"item": "WIRE", "qty": 100, "qty_rule": "Per Foot", "phase": "Pre-wire", "labor_hours": 0.5},
			{"item": "AMPCH", "qty": 2, "qty_rule": "Per Package", "phase": "Install", "labor_hours": 0.1},
		],
		"labor": [{"phase": "Programming", "hours": 0.25, "basis": "Per Zone"}],
	}
	pkg.update(overrides)
	return pkg


def qty_of(result, item, alternative=False):
	return sum(m.qty for m in result.materials if m.item_code == item and m.is_alternative == alternative)


class QuantityRules(unittest.TestCase):
	def test_worked_package_one_unit(self):
		r = engine.expand_package(speaker_pair(), {}, ITEMS)
		self.assertEqual([m.item_code for m in r.materials], ["SPK", "BRKT", "WIRE", "AMPCH"])
		self.assertEqual(qty_of(r, "BRKT"), 2)
		self.assertEqual(qty_of(r, "WIRE"), 100)
		self.assertEqual(r.labor_hours, {"Trim": 0.5, "Pre-wire": 0.75, "Install": 0.1, "Programming": 0.25})
		self.assertEqual(r.total_labor_hours, 1.6)

	def test_units_and_zones_scale_their_own_rows(self):
		r = engine.expand_package(speaker_pair(), {}, ITEMS, units=3, zones=2)
		self.assertEqual(qty_of(r, "SPK"), 3)
		self.assertEqual(qty_of(r, "WIRE"), 300)
		self.assertEqual(r.labor_hours["Pre-wire"], 2.25)
		self.assertEqual(r.labor_hours["Programming"], 0.5)  # per zone, not per unit

	def test_measured_run_replaces_footage_estimate(self):
		r = engine.expand_package(speaker_pair(), {}, ITEMS, units=2, run_length_ft=137.5)
		self.assertEqual(qty_of(r, "WIRE"), 137.5)
		self.assertEqual(qty_of(r, "SPK"), 2)

	def test_fixed_rule_ignores_units(self):
		pkg = {
			"name": "Rack",
			"system": "Network",
			"components": [{"item": "AVR", "qty": 1, "qty_rule": "Fixed", "phase": "Install"}],
		}
		r = engine.expand_package(pkg, {}, ITEMS, units=4)
		self.assertEqual(qty_of(r, "AVR"), 1)
		self.assertEqual(r.labor_hours, {"Install": 1.0, "Programming": 1.5})  # item defaults x qty

	def test_whole_number_units_round_up(self):
		pkg = {"name": "Half", "components": [{"item": "BRKT", "qty": 0.5, "qty_rule": "Per Package"}]}
		self.assertEqual(qty_of(engine.expand_package(pkg, {}, ITEMS, units=3), "BRKT"), 2)

	def test_item_default_labor_when_row_has_none(self):
		pkg = {
			"name": "P",
			"components": [{"item": "SPK", "qty": 2, "qty_rule": "Per Package", "phase": "Trim"}],
		}
		self.assertEqual(engine.expand_package(pkg, {}, ITEMS, units=2).labor_hours, {"Trim": 2.0})
		pkg["components"][0]["use_item_labor"] = 0
		self.assertEqual(engine.expand_package(pkg, {}, ITEMS, units=2).labor_hours, {})

	def test_bad_inputs(self):
		with self.assertRaises(engine.PackageError):
			engine.expand_package(speaker_pair(), {}, ITEMS, units=0)
		with self.assertRaises(engine.PackageError):
			engine.expand_package(
				{"name": "X", "components": [{"item": "SPK", "qty_rule": "Per Room"}]}, {}, ITEMS
			)
		with self.assertRaises(engine.PackageError):
			engine.expand_package({"name": "X", "components": [{"item": "NOPE", "qty": 1}]}, {}, ITEMS)


class OptionsAndAlternates(unittest.TestCase):
	def test_alternate_group_follows_its_default_and_has_no_labor(self):
		pkg = speaker_pair()
		pkg["components"][0]["alternate_group"] = "Speaker"
		pkg["components"].append(
			{
				"item": "SPK8",
				"qty": 1,
				"qty_rule": "Per Package",
				"phase": "Trim",
				"labor_hours": 0.5,
				"alternate_group": "Speaker",
			}
		)
		r = engine.expand_package(pkg, {}, ITEMS)
		self.assertEqual([m.item_code for m in r.materials][:2], ["SPK", "SPK8"])
		self.assertTrue(r.materials[1].is_alternative)
		self.assertEqual(r.labor_hours["Trim"], 0.5)

	def test_optional_left_out_unless_included(self):
		pkg = speaker_pair()
		pkg["components"].append(
			{"item": "AVR", "qty": 1, "qty_rule": "Fixed", "phase": "Install", "optional": 1}
		)
		self.assertEqual(qty_of(engine.expand_package(pkg, {}, ITEMS), "AVR"), 0)
		r = engine.expand_package(pkg, {}, ITEMS, include_optional=True)
		self.assertEqual(qty_of(r, "AVR"), 1)
		self.assertEqual(r.labor_hours["Install"], 1.1)


class Tasks(unittest.TestCase):
	def test_every_labor_hour_is_a_task(self):
		r = engine.expand_package(speaker_pair(), {}, ITEMS, units=3, zones=2)
		by_phase = {}
		for t in r.tasks:
			by_phase[t.phase] = round(by_phase.get(t.phase, 0) + t.hours, 4)
		self.assertEqual(by_phase, r.labor_hours)

	def test_task_titles_skills_and_notes(self):
		pkg = speaker_pair()
		pkg["components"][2].update(
			{"task": "Pull speaker wire", "skill": "Technician", "task_notes": "Label both ends"}
		)
		pkg["labor"][0].update({"description": "Program and tune", "skill": "Programmer"})
		items = dict(ITEMS, SPK={**ITEMS["SPK"], "item_name": "In-ceiling speaker pair"})
		r = engine.expand_package(pkg, {}, items, units=2)
		tasks = {t.title: t for t in r.tasks}
		self.assertEqual(tasks["Pull speaker wire"].notes, "Label both ends")
		self.assertEqual(tasks["Pull speaker wire"].hours, 1.0)
		self.assertEqual(tasks["Program and tune"].skill, "Programmer")
		self.assertIn("In-ceiling speaker pair", tasks)  # untitled row falls back to the item name
		self.assertEqual(tasks["In-ceiling speaker pair"].quantity, 2)

	def test_item_default_tasks_list(self):
		items = dict(
			ITEMS,
			AVR={
				"whole_number": True,
				"item_name": "AV receiver",
				"labor": [
					{"task": "Rack receiver", "phase": "Install", "hours": 1.0, "skill": "Technician"},
					{
						"task": "Calibrate",
						"phase": "Programming",
						"hours": 1.5,
						"skill": "Programmer",
						"notes": "Save report",
					},
				],
			},
		)
		pkg = {"name": "P", "components": [{"item": "AVR", "qty": 2, "qty_rule": "Fixed"}]}
		r = engine.expand_package(pkg, {}, items)
		self.assertEqual(
			[(t.title, t.hours, t.skill) for t in r.tasks],
			[("Rack receiver", 2.0, "Technician"), ("Calibrate", 3.0, "Programmer")],
		)
		self.assertEqual(r.tasks[1].notes, "Save report")

	def test_same_task_in_nested_packages_merges(self):
		media = {
			"name": "Media Room",
			"components": [
				{
					"component_type": "Package",
					"package": "Ceiling Speaker Pair",
					"qty": 2,
					"qty_rule": "Fixed",
				}
			],
		}
		r = engine.expand_package(media, {"Ceiling Speaker Pair": speaker_pair()}, ITEMS)
		trim = [t for t in r.tasks if t.phase == "Trim"]
		self.assertEqual(len(trim), 1)
		self.assertEqual(trim[0].hours, 1.0)

	def test_alternatives_have_no_tasks(self):
		pkg = speaker_pair()
		pkg["components"][0]["alternate_group"] = "Speaker"
		pkg["components"].insert(
			1,
			{
				"item": "SPK8",
				"qty": 1,
				"phase": "Trim",
				"labor_hours": 0.7,
				"alternate_group": "Speaker",
				"task": "Alt",
			},
		)
		r = engine.expand_package(pkg, {}, ITEMS)
		self.assertNotIn("Alt", [t.title for t in r.tasks])


class Nesting(unittest.TestCase):
	def test_nested_package_scales_by_row_and_merges_lines(self):
		media = {
			"name": "Media Room",
			"system": "Video",
			"components": [
				{
					"component_type": "Package",
					"package": "Ceiling Speaker Pair",
					"qty": 2,
					"qty_rule": "Fixed",
				},
				{"item": "AVR", "qty": 1, "qty_rule": "Fixed", "phase": "Install"},
				{"item": "BRKT", "qty": 1, "qty_rule": "Fixed", "phase": "Pre-wire"},
			],
			"labor": [{"phase": "Programming", "hours": 2, "basis": "Fixed"}],
		}
		r = engine.expand_package(media, {"Ceiling Speaker Pair": speaker_pair()}, ITEMS, units=1)
		self.assertEqual(qty_of(r, "SPK"), 2)
		self.assertEqual(qty_of(r, "BRKT"), 5)  # 4 from the speakers + 1, merged (same phase)
		self.assertEqual(len([m for m in r.materials if m.item_code == "BRKT"]), 1)
		self.assertEqual(r.labor_hours["Programming"], 0.25 + 1.5 + 2)
		systems = {m.item_code: m.system for m in r.materials}
		self.assertEqual(systems["SPK"], "Audio")  # the nested package's own system
		self.assertEqual(systems["WIRE"], "Audio")  # the package's system wins over the item's
		self.assertEqual(systems["AVR"], "Video")

	def test_item_system_used_when_package_has_none(self):
		pkg = {"name": "Loose", "components": [{"item": "WIRE", "qty": 10, "qty_rule": "Per Foot"}]}
		self.assertEqual(engine.expand_package(pkg, {}, ITEMS).materials[0].system, "Infrastructure")

	def test_cycle_is_refused(self):
		a = {"name": "A", "components": [{"component_type": "Package", "package": "B", "qty": 1}]}
		b = {"name": "B", "components": [{"component_type": "Package", "package": "A", "qty": 1}]}
		with self.assertRaisesRegex(engine.PackageError, "includes itself"):
			engine.expand_package(a, {"A": a, "B": b}, ITEMS)


if __name__ == "__main__":
	unittest.main()
