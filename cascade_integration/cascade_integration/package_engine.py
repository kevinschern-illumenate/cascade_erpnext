# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Package expansion engine: one CI Package in, quote lines out.

This module is pure Python (no ``frappe`` import) so the quantity and labor rules can be
unit tested without a site. ``api/packages.py`` loads the package and item data from the
database, calls :func:`expand_package` and writes the result into a Quotation.

Rules (see README, "Package engine"):

Inputs when a package is added to a room:
    ``units``          how many of the package (for example 3 ceiling speaker pairs)
    ``zones``          audio or control zones the package serves (default 1)
    ``run_length_ft``  a measured cable length for the whole add; replaces the
                       per-unit footage estimate on "Per Foot" components

Component quantity rules:
    Per Package   qty x units
    Fixed         qty, once per add, whatever the units
    Per Zone      qty x zones
    Per Foot      qty is feet per package unit (qty x units), unless a measured
                  ``run_length_ft`` is given, which then replaces it

Every labor hour belongs to a task (``Expansion.tasks``): a title, phase, estimated hours,
skill and checklist notes. The labor hours by phase are the sum of the tasks, so the quote's
labor lines and the job's task list always agree.

Labor on a component row is hours per package unit, in the row's phase, and scales the
same way as the row (units, once, or zones). When a row has no hours and "use item labor"
is on, the item's default hours per phase are multiplied by the component quantity.
Package labor rows (labor not tied to a component, such as programming) have their own
basis: Per Package, Per Zone or Fixed.

Each material line takes the system of the package it came from (a nested package's own
system), and the item's system only when the package has none, so a proposal totals the
wire and brackets of a speaker package under Audio.

Optional components are left out unless ``include_optional`` is set (the "add-ons the
client can tick" in the plan are a later, custom option group). Every component of an
alternate group after the first becomes an alternative line (ERPNext ``is_alternative``),
placed right after the group's default line as ERPNext requires: shown on the quote, left
out of the total and of the labor hours, and picked when the Sales Order is made.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

QTY_RULES = ("Per Package", "Fixed", "Per Zone", "Per Foot")
LABOR_BASES = ("Per Package", "Per Zone", "Fixed")
MAX_DEPTH = 5


class PackageError(ValueError):
	"""A package that cannot be expanded (bad rule, cycle, missing item)."""


@dataclass
class MaterialLine:
	item_code: str
	qty: float
	phase: str | None
	system: str | None
	is_alternative: bool = False
	alternate_group: str | None = None
	source_package: str | None = None  # the (nested) package the line came from
	description: str | None = None


@dataclass
class TaskLine:
	"""One job task: what has to be done, in which phase, and the estimated hours."""

	title: str
	phase: str | None
	hours: float
	skill: str | None = None
	notes: str | None = None
	source_package: str | None = None
	item_code: str | None = None
	quantity: float | None = None  # how many items or package units the task covers


@dataclass
class Expansion:
	package: str
	units: float
	zones: int
	materials: list[MaterialLine] = field(default_factory=list)
	labor_hours: dict[str, float] = field(default_factory=dict)  # phase -> hours
	tasks: list[TaskLine] = field(default_factory=list)

	@property
	def total_labor_hours(self) -> float:
		return round(sum(self.labor_hours.values()), 3)

	def add_task(self, task: TaskLine) -> None:
		"""Record a task; its hours count toward the labor of its phase."""
		if not task.phase or not task.hours:
			return
		task.hours = round(task.hours, 4)
		for existing in self.tasks:
			same = (existing.title, existing.phase, existing.source_package, existing.item_code)
			if same == (task.title, task.phase, task.source_package, task.item_code):
				existing.hours = round(existing.hours + task.hours, 4)
				existing.quantity = (existing.quantity or 0) + (task.quantity or 0)
				break
		else:
			self.tasks.append(task)
		self.add_labor(task.phase, task.hours)

	def add_labor(self, phase: str | None, hours: float) -> None:
		if not phase or not hours:
			return
		self.labor_hours[phase] = round(self.labor_hours.get(phase, 0.0) + hours, 4)


def _multiplier(rule: str, units: float, zones: int) -> float:
	if rule == "Fixed":
		return 1.0
	if rule == "Per Zone":
		return float(zones)
	return float(units)  # Per Package, Per Foot


def component_qty(row: dict, units: float, zones: int, run_length_ft: float | None) -> float:
	"""Quantity of one component row for one add of the package."""
	rule = row.get("qty_rule") or "Per Package"
	if rule not in QTY_RULES:
		raise PackageError(f"Unknown quantity rule {rule!r}")
	qty = float(row.get("qty") or 0)
	if rule == "Per Foot" and run_length_ft:
		return float(run_length_ft)
	return qty * _multiplier(rule, units, zones)


def _round_qty(qty: float, whole_number: bool) -> float:
	if whole_number:
		return float(math.ceil(round(qty, 6)))
	return round(qty, 3)


def expand_package(
	package: dict,
	packages: dict[str, dict],
	items: dict[str, dict],
	units: float = 1,
	zones: int = 1,
	run_length_ft: float | None = None,
	include_optional: bool = False,
) -> Expansion:
	"""Expand ``package`` into material lines and labor hours by phase.

	``package`` and each value of ``packages`` (nested packages, by name) are dicts:
	``{"name", "system", "components": [...], "labor": [...]}``. ``items`` maps an item
	code to ``{"whole_number": bool, "system": str, "item_name": str, "labor": [task, ...]}``
	where each task is ``{"task", "phase", "hours" (per unit), "skill", "notes"}``.
	``include_optional`` adds optional components as normal (priced) lines.
	"""
	units = float(units or 0)
	zones = int(zones or 1)
	if units <= 0:
		raise PackageError("Quantity must be more than zero")
	result = Expansion(package=package["name"], units=units, zones=zones)
	_expand_into(result, package, packages, items, units, zones, run_length_ft, include_optional, (), False)
	result.materials = _order_alternatives(_merge(result.materials))
	return result


def _expand_into(
	result, package, packages, items, units, zones, run_length_ft, include_optional, path, alternative
):
	name = package["name"]
	if name in path:
		raise PackageError("Package {} includes itself: {}".format(name, " > ".join([*path, name])))
	if len(path) >= MAX_DEPTH:
		raise PackageError(f"Packages are nested more than {MAX_DEPTH} levels deep at {name}")
	path = (*path, name)
	system = package.get("system")
	seen_groups: set[str] = set()

	for row in package.get("components") or []:
		group = (row.get("alternate_group") or "").strip() or None
		row_alt = alternative
		if row.get("optional") and not include_optional:
			continue
		if group:
			if group in seen_groups:
				row_alt = True
			seen_groups.add(group)

		rule = row.get("qty_rule") or "Per Package"
		qty = component_qty(row, units, zones, run_length_ft)
		if qty <= 0:
			continue
		phase = row.get("phase")

		if (row.get("component_type") or "Item") == "Package":
			child_name = row.get("package")
			child = packages.get(child_name)
			if not child:
				raise PackageError(f"Nested package {child_name!r} was not found")
			_expand_into(result, child, packages, items, qty, zones, None, include_optional, path, row_alt)
			continue

		item_code = row.get("item")
		info = items.get(item_code)
		if info is None:
			raise PackageError(f"Item {item_code!r} in package {name} was not found")
		result.materials.append(
			MaterialLine(
				item_code=item_code,
				qty=_round_qty(qty, info.get("whole_number", False)),
				phase=phase,
				system=system or info.get("system"),
				is_alternative=row_alt,
				alternate_group=group,
				source_package=name,
				description=row.get("notes") or None,
			)
		)
		if row_alt:
			continue  # alternatives carry no labor until they are chosen
		item_name = info.get("item_name") or item_code
		hours = float(row.get("labor_hours") or 0)
		if hours:
			result.add_task(
				TaskLine(
					title=row.get("task") or item_name,
					phase=phase,
					hours=hours * _multiplier(rule, units, zones),
					skill=row.get("skill"),
					notes=row.get("task_notes"),
					source_package=name,
					item_code=item_code,
					quantity=qty,
				)
			)
		elif row.get("use_item_labor", 1):
			for task in _item_tasks(info):
				result.add_task(
					TaskLine(
						title=task.get("task") or item_name,
						phase=task.get("phase"),
						hours=float(task.get("hours") or 0) * qty,
						skill=task.get("skill"),
						notes=task.get("notes"),
						source_package=name,
						item_code=item_code,
						quantity=qty,
					)
				)

	if alternative:
		return
	for row in package.get("labor") or []:
		basis = row.get("basis") or "Per Package"
		if basis not in LABOR_BASES:
			raise PackageError(f"Unknown labor basis {basis!r}")
		mult = _multiplier(basis, units, zones)
		result.add_task(
			TaskLine(
				title=row.get("description") or row.get("task") or f"{row.get('phase')}: {name}",
				phase=row.get("phase"),
				hours=float(row.get("hours") or 0) * mult,
				skill=row.get("skill"),
				notes=row.get("notes"),
				source_package=name,
				quantity=mult,
			)
		)


def _item_tasks(info: dict) -> list[dict]:
	"""An item's default tasks: a list of task dicts, or the older ``{phase: hours}`` form."""
	labor = info.get("labor") or []
	if isinstance(labor, dict):
		return [{"phase": phase, "hours": hours} for phase, hours in labor.items()]
	return labor


def _merge(lines: list[MaterialLine]) -> list[MaterialLine]:
	"""Merge lines of the same item, phase and alternative status, keeping first-seen order."""
	merged: dict[tuple, MaterialLine] = {}
	for line in lines:
		key = (line.item_code, line.phase, line.is_alternative, line.alternate_group, line.description)
		if key in merged:
			merged[key].qty = round(merged[key].qty + line.qty, 3)
		else:
			merged[key] = line
	return list(merged.values())


def _order_alternatives(lines: list[MaterialLine]) -> list[MaterialLine]:
	"""Put each alternative right after its group's default line.

	ERPNext treats an ``is_alternative`` row as an alternative to the row above it, so
	alternatives must follow the default of their group.
	"""
	ordered: list[MaterialLine] = []
	pending: dict[str, list[MaterialLine]] = {}
	for line in lines:
		if line.is_alternative and line.alternate_group:
			pending.setdefault(line.alternate_group, []).append(line)
	for line in lines:
		if line.is_alternative and line.alternate_group:
			continue
		ordered.append(line)
		if line.alternate_group:
			ordered.extend(pending.pop(line.alternate_group, []))
	for rest in pending.values():  # whole group nested under an alternative
		ordered.extend(rest)
	return ordered
