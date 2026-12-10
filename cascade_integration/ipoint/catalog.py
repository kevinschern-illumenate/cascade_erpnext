"""Plan the product catalog: labor phases, units, brands, item groups, suppliers, items, packages.

Pure Python: reads a :class:`~cascade_integration.ipoint.source.Source` and returns a
:class:`CatalogPlan` of plain dicts shaped like the ERPNext / Cascade documents, plus the
exceptions found on the way. ``load`` writes the plan into a site.

How iPoint's catalog maps (details and reasons in docs/ipoint-mapping.md):

* Item (M_Inventory) -> Item. Code = Part_Number (unique without regard to case; clashes get
  the item name or a number added). ``ci_source_id`` = id_Serial, the key packages use.
* Labor rate (M_Labor_Rates) -> CI Phase, keeping iPoint's phase names (they combine trade
  and stage: "LV Trim", "Residential Elec Prewire"), with the labor item and cost per hour.
* An item's labor_Phase + labor_Time -> one default task on the item (hours per unit).
* Flagged package -> CI Package. A child row that is a labor item becomes a package labor row
  (hours = qty x the labor item's hours); any other child is a component. Labor overrides on
  the row become the component's own phase and hours.
* Item with accessories (not flagged, but has child rows) -> CI Package named
  "<item> (with accessories)" whose first component is the item itself.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from cascade_integration.ipoint import SOURCE_SYSTEM
from cascade_integration.ipoint.clean import (
	UniqueNames,
	block,
	docname,
	flag,
	is_num,
	key,
	num,
	preferred_spellings,
	text,
	uom,
)
from cascade_integration.ipoint.report import Exceptions
from cascade_integration.ipoint.source import Source

STAGE = "catalog"
ROOT_GROUP = "iPoint Catalog"
PACKAGE_GROUP = "iPoint Packages"
UNCATEGORIZED_GROUP = "iPoint Uncategorized"
LABOR_GROUP = "Cascade Labor"
SELLING = "Standard Selling"
BUYING = "Standard Buying"

# First match wins. Matched against "category | type | item name | manufacturer" in lower case.
SYSTEM_RULES: list[tuple[str, str]] = [
	("Surveillance", r"camera|surveillance|\bnvr\b|\bdvr\b|luma\b"),
	(
		"Security",
		r"security|alarm|smoke|\bco detector|heat detector|siren|door contact|motion sensor|dsc\b|honeywell vista|qolsys",
	),
	("Shades", r"shade|blind|drapery|somfy|motorized window"),
	(
		"Lighting Control",
		r"lighting control|lutron|keypad|dimmer|\bradiora|homeworks|caseta|vantage|nlight|lighting contactor",
	),
	(
		"Network",
		r"network|wifi|wi-fi|wireless access|access point|router|\bswitch(es)?\b|ethernet|araknis|ubiquiti|unifi|ruckus|pakedge|modem",
	),
	("Control", r"control4|savant|crestron|\burc\b|remote|touch ?screen|\bcontroller\b|josh\.ai|\bcontrol\b"),
	(
		"Video",
		r"a/v distribution|\btv\b|television|display|projector|screen|video|hdmi|hdbaset|matri(x|ces)|\bmount|articulating|apple tv|roku|cable box|balun",
	),
	(
		"Audio",
		r"speaker|audio|amplifier|\bamp\b|subwoofer|sonos|sonance|triad|james loud|episode|polk|receiver|soundbar|stereo",
	),
	(
		"Electrical",
		r"elec|recept|outlet|circuit|\d+ ?a(mp)? (commercial )?(circuit|service)|services? and gear|4 square|breaker|romex|\bnm-?b\b|thhn|conduit|\bemt\b|\bpvc\b|rigid|carflex|smurf|"
		r"panel|generator|fixture|lamp|\bled\b|light|switch|gfci|afci|meter|wire ?nut|box|mud ?ring|strut|"
		r"\bfan|heater|t-?stat|thermostat|transformer|contactor|fuse|ballast|car charger|ev charger|solar|"
		r"weatherhead|gutter|bushing|locknut|strap|grounding|range|dryer|hvac|pool",
	),
	(
		"Infrastructure",
		r"rack|cable|wire|wallplate|wall plate|plate|insert|keystone|jack|patch|surge|power|ups\b|bracket|interconnect|enclosure|termination",
	),
]
_SYSTEM_RES = [(s, re.compile(p)) for s, p in SYSTEM_RULES]

SKILLS = (
	(r"elec|commercial", "Licensed Electrician"),
	(r"program", "Programmer"),
	(r"project management|estimat|walkthrough|meeting", "Project Manager"),
)


def system_for(*parts: str) -> str | None:
	haystack = " | ".join(text(p).lower() for p in parts if p)
	for system, pattern in _SYSTEM_RES:
		if pattern.search(haystack):
			return system
	return None


def skill_for(phase: str) -> str:
	low = phase.lower()
	for pattern, skill in SKILLS:
		if re.search(pattern, low):
			return skill
	return "Technician"


@dataclass
class CatalogPlan:
	phases: list[dict] = field(default_factory=list)
	uoms: list[str] = field(default_factory=list)
	brands: list[str] = field(default_factory=list)
	item_groups: list[dict] = field(default_factory=list)  # parents before children
	suppliers: list[dict] = field(default_factory=list)
	items: list[dict] = field(default_factory=list)
	packages: list[dict] = field(default_factory=list)  # nested packages after the packages they use
	code_by_serial: dict[str, str] = field(default_factory=dict)
	code_by_id: dict[str, str] = field(default_factory=dict)  # invoice lines use M_Inventory.id
	category_map: list[dict] = field(default_factory=list)
	phase_map: list[dict] = field(default_factory=list)
	exceptions: Exceptions = field(default_factory=Exceptions)

	def counts(self) -> dict[str, int]:
		return {
			"CI Phase": len(self.phases),
			"UOM": len(self.uoms),
			"Brand": len(self.brands),
			"Item Group": len(self.item_groups),
			"Supplier": len(self.suppliers),
			"Item": len(self.items),
			"Item Price": sum(len(i["prices"]) for i in self.items),
			"CI Package": len(self.packages),
		}


def _overrides(src: Source, name: str, key_col: str) -> dict[str, dict]:
	"""Optional mapping files Kevin can edit (written to the report on every run)."""
	return {key(r.get(key_col)): r for r in src.read(name) if text(r.get(key_col))}


def plan_catalog(src: Source, taken_names: set[str] | None = None) -> CatalogPlan:
	plan = CatalogPlan()
	ex = plan.exceptions
	items = src.read("items.csv")
	rates = src.read("lookup_M_Labor_Rates.csv")
	vendors = src.read("lookup_M_Vendors.csv")

	# ---- de-duplicate items that share an id_Serial (keep the active, most recently changed)
	by_serial: dict[str, list[dict]] = defaultdict(list)
	for row in items:
		by_serial[text(row["id_Serial"])].append(row)
	kept: list[dict] = []
	alias_ids: dict[str, str] = {}  # dropped duplicate's M_Inventory.id -> kept row's id
	for serial, rows in by_serial.items():
		rows.sort(key=lambda r: (flag(r.get("Active")), text(r.get("z_modificationTimestamp"))), reverse=True)
		kept.append(rows[0])
		for dup in rows[1:]:
			alias_ids[text(dup["id"])] = text(rows[0]["id"])
			ex.add(
				STAGE,
				"skipped",
				"duplicate id_Serial",
				serial,
				text(dup.get("item")),
				f"kept '{text(rows[0].get('item'))}' (active={rows[0].get('Active')}); invoice lines on this copy point to it",
			)
	items = kept
	by_serial_one = {text(r["id_Serial"]): r for r in items}
	by_id = {text(r["id"]): r for r in items}

	# ---- labor phases
	phase_over = _overrides(src, "mapping_phases.csv", "ipoint_phase")
	phase_by_rate_id: dict[str, str] = {}
	phase_by_name: dict[str, str] = {}
	labor_item_ids: dict[str, str] = {}  # M_Inventory.id of a labor item -> phase
	rates.sort(key=lambda r: num(r.get("Sort"), 99))
	for i, r in enumerate(rates, 1):
		name = docname(r.get("laborPhase"))
		if not name:
			continue
		over = phase_over.get(key(name), {})
		target = docname(over.get("ci_phase")) or name
		phase_by_rate_id[text(r["id"])] = target
		phase_by_name[key(name)] = target
		labor_item_ids[text(r.get("id_Item"))] = target
		if any(p["phase_name"] == target for p in plan.phases):
			continue
		licensed = over.get("requires_license")
		plan.phases.append(
			{
				"phase_name": target,
				"sort_order": 100 + i * 10,
				"cost_per_hour": num(r.get("laborCost")),
				"requires_license": int(flag(licensed))
				if licensed not in (None, "")
				else int(skill_for(name) == "Licensed Electrician"),
				"labor_item_id": text(r.get("id_Item")),
				"hidden_from_tech": int(flag(r.get("Flag_Hide_From_Tech"))),
				"source_id": text(r["id"]),
			}
		)
		plan.phase_map.append(
			{
				"ipoint_phase": name,
				"ci_phase": target,
				"skill": skill_for(name),
				"requires_license": plan.phases[-1]["requires_license"],
				"cost_per_hour": num(r.get("laborCost")),
				"sell_per_hour": num(r.get("laborPrice")),
			}
		)

	def phase_of(item: dict) -> str | None:
		pid = text(item.get("labor_Phase"))
		if pid in phase_by_rate_id:
			return phase_by_rate_id[pid]
		return phase_by_name.get(key(item.get("labor_Phase_Name")))

	def is_labor(item: dict) -> bool:
		return text(item.get("id_Class")) == "Labor" or flag(item.get("Flag_Labor_Only"))

	# Labor items that are not a rate's own item: alias to their phase ("Rough in Task" ->
	# Residential Elec Prewire), or become a phase of their own ("Finish").
	for item in items:
		if not is_labor(item) or text(item["id"]) in labor_item_ids:
			continue
		alias = phase_by_name.get(key(item.get("item"))) or phase_of(item)
		if alias:
			labor_item_ids[text(item["id"])] = alias
			continue
		name = docname(item.get("item"))
		labor_item_ids[text(item["id"])] = name
		phase_by_name[key(name)] = name
		plan.phases.append(
			{
				"phase_name": name,
				"sort_order": 400 + len(plan.phases) * 10,
				"cost_per_hour": num(item.get("Unit_Cost")),
				"requires_license": int(skill_for(name) == "Licensed Electrician"),
				"labor_item_id": text(item["id"]),
				"hidden_from_tech": 0,
				"source_id": text(item["id_Serial"]),
			}
		)
		plan.phase_map.append(
			{
				"ipoint_phase": name,
				"ci_phase": name,
				"skill": skill_for(name),
				"requires_license": plan.phases[-1]["requires_license"],
				"cost_per_hour": num(item.get("Unit_Cost")),
				"sell_per_hour": num(item.get("Unit_Price")),
			}
		)
		ex.add(
			STAGE,
			"note",
			"labor item without a labor rate",
			text(item["id_Serial"]),
			name,
			"made its own CI Phase from the item's price and cost",
		)

	# ---- item codes (unique without regard to case), item groups, brands, units
	names = UniqueNames(taken_names or ())
	for item in sorted(
		items, key=lambda r: (not flag(r.get("Active")), text(r.get("Part_Number")).casefold())
	):
		pn = docname(item.get("Part_Number"))
		nm = docname(item.get("item"))
		wanted = pn or nm or f"IP-{text(item['id_Serial'])[:8]}"
		code = names.take(wanted, suffix=nm if nm and key(nm) != key(pn) else text(item["id_Serial"])[:8])
		if not pn:
			ex.add(
				STAGE,
				"changed",
				"no part number",
				text(item["id_Serial"]),
				nm,
				f"item code '{code}' from the name",
			)
		elif code != pn:
			ex.add(
				STAGE,
				"changed",
				"part number used twice",
				text(item["id_Serial"]),
				nm,
				f"item code '{code}' instead of '{pn}'",
			)
		plan.code_by_serial[text(item["id_Serial"])] = code
		plan.code_by_id[text(item["id"])] = code
	for dup_id, kept_id in alias_ids.items():
		if kept_id in plan.code_by_id:
			plan.code_by_id[dup_id] = plan.code_by_id[kept_id]

	cat_over = _overrides(src, "mapping_categories.csv", "category")
	cat_spelling = preferred_spellings(i.get("category") for i in items)
	brand_spelling = preferred_spellings(i.get("manufacturer") for i in items)
	cat_counts = Counter(key(i.get("category")) for i in items if text(i.get("category")))
	group_of_cat: dict[str, str] = {}
	system_of_cat: dict[str, str | None] = {}
	groups: dict[str, str] = {
		ROOT_GROUP: "",
		PACKAGE_GROUP: ROOT_GROUP,
		UNCATEGORIZED_GROUP: ROOT_GROUP,
		LABOR_GROUP: "",
	}
	group_names = UniqueNames(set(plan.code_by_serial.values()) | set(groups))
	for ck, spelling in sorted(cat_spelling.items(), key=lambda kv: kv[1].casefold()):
		over = cat_over.get(ck, {})
		group = docname(over.get("item_group")) or group_names.take(spelling, suffix="Category")
		groups.setdefault(group, ROOT_GROUP)
		group_of_cat[ck] = group
		sys_over = text(over.get("system"))
		system_of_cat[ck] = sys_over if sys_over else (None if over else system_for(spelling))
		if over and not sys_over:
			system_of_cat[ck] = None
		plan.category_map.append(
			{
				"category": spelling,
				"items": cat_counts[ck],
				"item_group": group,
				"system": system_of_cat[ck] or "",
			}
		)
	plan.item_groups = [
		{"item_group_name": g, "parent_item_group": p, "is_group": int(g in (ROOT_GROUP,))}
		for g, p in sorted(groups.items(), key=lambda kv: (kv[1] != "", kv[1] == ROOT_GROUP, kv[0]))
	]
	plan.brands = sorted(set(docname(b) for b in brand_spelling.values() if docname(b)))

	# ---- suppliers
	sup_names = UniqueNames()
	supplier_by_id: dict[str, str] = {}
	for v in vendors:
		nm = docname(v.get("name"))
		if not nm:
			ex.add(STAGE, "skipped", "vendor without a name", text(v.get("id")))
			continue
		sname = sup_names.take(nm, suffix=text(v.get("id"))[:8])
		supplier_by_id[text(v["id"])] = sname
		plan.suppliers.append(
			{
				"supplier_name": sname,
				"disabled": int(flag(v.get("archive"))),
				"source_id": text(v["id"]),
				"email": text(v.get("email")),
				"phone": text(v.get("phone_Main")),
				"contact": text(v.get("primary_Contact")),
				"quickbooks_id": text(v.get("id_QuickBooks")),
			}
		)

	# ---- items
	uoms: set[str] = set()
	for item in items:
		serial = text(item["id_Serial"])
		code = plan.code_by_serial[serial]
		nm = docname(item.get("item")) or code
		labor = is_labor(item)
		kind = text(item.get("item_type"))
		ck = key(item.get("category"))
		if labor:
			group, stock_uom, system = LABOR_GROUP, "Hour", None
		else:
			if kind == "package":
				group = PACKAGE_GROUP
			else:
				group = group_of_cat.get(ck, UNCATEGORIZED_GROUP)
			stock_uom, known = uom(item.get("unit"))
			if not known:
				ex.add(
					STAGE, "changed", "unknown unit", serial, nm, f"unit '{text(item.get('unit'))}' -> Nos"
				)
			system = system_of_cat.get(ck) if ck in system_of_cat else None
			system = system or system_for(
				item.get("category"), item.get("type"), nm, item.get("manufacturer")
			)
		uoms.add(stock_uom)
		brand = brand_spelling.get(key(item.get("manufacturer")))
		desc = block(item.get("Description_Customer")) or nm
		memo = block(item.get("Memo"))
		if memo and key(memo) not in key(desc):
			desc = f"{desc}\n\n{memo}"
		sell = num(item.get("Unit_Price"), None)
		cost = num(item.get("Unit_Cost"), None)
		if not is_num(item.get("Unit_Price")) and text(item.get("Unit_Price")):
			ex.add(
				STAGE,
				"changed",
				"price is not a number",
				serial,
				nm,
				f"Unit_Price '{text(item.get('Unit_Price'))}' left out",
			)
		if (cost or 0) < 0 or (sell or 0) < 0:
			ex.add(
				STAGE,
				"note",
				"negative price or cost",
				serial,
				nm,
				f"price {sell}, cost {cost} (a discount line?)",
			)
		prices = {}
		if sell is not None:
			prices[SELLING] = sell
		if cost is not None:
			prices[BUYING] = cost
		default_labor = []
		phase = phase_of(item)
		hours = num(item.get("labor_Time"), 0)
		if phase and hours and not labor:
			default_labor.append({"task": "", "phase": phase, "hours": hours, "skill": skill_for(phase)})
		elif hours and not phase and not labor:
			ex.add(
				STAGE, "changed", "labor hours without a phase", serial, nm, f"{hours} h per unit left out"
			)
		link = text(item.get("hyperlink"))
		plan.items.append(
			{
				"item_code": code,
				"item_name": docname(nm, 140),
				"description": desc,
				"item_group": group,
				"stock_uom": stock_uom,
				"is_stock_item": int(
					text(item.get("id_Class")) == "Inventory" and kind == "inventory" and not labor
				),
				"is_sales_item": 1,
				"is_purchase_item": int(not labor),
				"include_item_in_manufacturing": 0,
				"brand": brand,
				"disabled": int(not flag(item.get("Active"))),
				"valuation_rate": max(cost or 0, 0),
				"ci_model_number": docname(item.get("Part_Number")),
				"ci_system": system,
				"ci_discontinued": int(flag(item.get("Flag_Discontinued"))),
				"ci_rack_units": int(num(item.get("rack_height_in_IU"), 0) or 0) or None,
				"ci_watts": num(item.get("Watts"), None),
				"ci_data_sheet": link if link.startswith("http") else None,
				"ci_source_system": SOURCE_SYSTEM,
				"ci_source_id": serial,
				"ci_default_labor": default_labor,
				"supplier": supplier_by_id.get(text(item.get("id_Vendor"))),
				"prices": prices,
				"_kind": kind,
				"_labor_phase": labor_item_ids.get(text(item["id"])) if labor else None,
				# A labor item's own hours per unit; 1 when blank (qty is then the hours).
				"_labor_hours": num(item.get("labor_Time"), 1.0),
			}
		)
	plan.uoms = sorted(uoms)
	item_by_serial = {i["ci_source_id"]: i for i in plan.items}
	for p in plan.phases:
		lab = by_id.get(p.pop("labor_item_id"))
		p["labor_item"] = plan.code_by_serial.get(text(lab["id_Serial"])) if lab else None

	_plan_packages(src, plan, by_serial_one, item_by_serial, phase_by_rate_id, system_of_cat, names)
	return plan


def _plan_packages(src, plan, by_serial, item_by_serial, phase_by_rate_id, system_of_cat, names):
	ex = plan.exceptions
	packages = src.read("packages.csv")
	children: dict[str, list[dict]] = defaultdict(list)
	for row in src.read("package_components.csv"):
		children[text(row["parent_id"])].append(row)
	pkg_names = UniqueNames()
	planned: dict[str, dict] = {}  # parent id_Serial -> package dict
	flagged = {text(p["id_Serial"]) for p in packages if text(p.get("package_kind")) == "flagged_package"}

	for parent_id in children:
		if parent_id not in by_serial:
			ex.add(
				STAGE,
				"skipped",
				"package parent not in items",
				parent_id,
				"",
				f"{len(children[parent_id])} component rows point to a deleted item",
			)

	seen_parents = set()
	for p in packages:
		serial = text(p["id_Serial"])
		if serial in seen_parents or serial not in by_serial:
			continue
		seen_parents.add(serial)
		item = by_serial[serial]
		nm = docname(item.get("item")) or plan.code_by_serial[serial]
		with_acc = serial not in flagged
		rows = children.get(serial, [])
		if not rows:
			ex.add(
				STAGE, "skipped", "empty package", serial, nm, "flagged as a package but has no components"
			)
			continue
		name = pkg_names.take(
			f"{nm} (with accessories)" if with_acc else nm, suffix=plan.code_by_serial[serial], limit=140
		)
		planned[serial] = {
			"package_name": name,
			"system": None,
			"disabled": int(not flag(item.get("Active"))),
			"proposal_description": block(item.get("Description_Customer")) or None,
			"components": [],
			"labor": [],
			"source_system": SOURCE_SYSTEM,
			"source_id": serial,
			"_rows": rows,
			"_with_accessories": with_acc,
			"_item": item,
		}

	for serial, pkg in planned.items():
		item = pkg.pop("_item")
		nm = pkg["package_name"]
		comps = pkg["components"]
		if pkg["_with_accessories"]:
			comps.append(
				{
					"component_type": "Item",
					"item": plan.code_by_serial[serial],
					"qty": 1,
					"qty_rule": "Per Package",
					"phase": item_by_serial[serial]["ci_default_labor"][0]["phase"]
					if item_by_serial[serial]["ci_default_labor"]
					else None,
					"use_item_labor": 1,
				}
			)
		systems = Counter()
		for row in sorted(
			pkg.pop("_rows"), key=lambda r: (num(r.get("Sort_Order"), 9999), text(r.get("id_JOIN")))
		):
			child_serial = text(row["child_id"])
			child = item_by_serial.get(child_serial)
			src_id = text(row.get("id_JOIN"))
			if not child:
				ex.add(
					STAGE,
					"skipped",
					"component item not in items",
					src_id,
					nm,
					f"child {child_serial} ({text(row.get('child_item'))}) was deleted in iPoint",
				)
				continue
			qty = num(row.get("qty"), None)
			if qty is None:
				ex.add(
					STAGE,
					"changed",
					"component without a quantity",
					src_id,
					nm,
					f"{child['item_code']}: qty 1 used",
				)
				qty = 1.0
			if qty <= 0:
				ex.add(STAGE, "skipped", "component with zero quantity", src_id, nm, child["item_code"])
				continue
			over_phase = phase_by_rate_id.get(text(row.get("id_Labor_Phase_Override")))
			over_time = num(row.get("labor_Time_Override"), None)
			if child["_labor_phase"]:
				# A labor item in a package is labor, not material: qty x the item's hours.
				per = over_time if over_time is not None else child["_labor_hours"]
				hours = round(qty * per, 4)
				phase = over_phase or child["_labor_phase"]
				if not hours:
					ex.add(
						STAGE,
						"note",
						"zero-hour labor marker",
						src_id,
						nm,
						f"'{child['item_name']}' row has no hours; left out",
					)
					continue
				pkg["labor"].append(
					{
						"description": child["item_name"],
						"phase": phase,
						"hours": hours,
						"basis": "Per Package",
						"skill": skill_for(phase),
					}
				)
				continue
			comp = {
				"component_type": "Item",
				"item": child["item_code"],
				"qty": qty,
				"qty_rule": "Per Package",
				"optional": int(not flag(row.get("Flag_Default"))),
				"use_item_labor": 1,
			}
			if (
				child_serial in planned
				and child["_kind"] == "package"
				and not planned[child_serial]["_with_accessories"]
			):
				comp = {
					**comp,
					"component_type": "Package",
					"package": planned[child_serial]["package_name"],
					"item": None,
				}
			default = child["ci_default_labor"][0] if child["ci_default_labor"] else None
			comp["phase"] = over_phase or (default["phase"] if default else None)
			if over_phase or over_time is not None:
				per = over_time if over_time is not None else (default["hours"] if default else 0)
				comp["labor_hours"] = round(qty * per, 4)
				comp["use_item_labor"] = 0
				comp["skill"] = skill_for(comp["phase"]) if comp["phase"] else None
			if comp["optional"]:
				ex.add(
					STAGE,
					"note",
					"component not on by default",
					src_id,
					nm,
					f"{child['item_code']} imported as optional",
				)
			if flag(row.get("Flag_Hidden")):
				ex.add(
					STAGE,
					"note",
					"hidden component",
					src_id,
					nm,
					f"{child['item_code']}: hidden on iPoint proposals; shown here",
				)
			if flag(row.get("Flag_Price_Override")):
				ex.add(
					STAGE,
					"note",
					"price override not carried",
					src_id,
					nm,
					f"{child['item_code']}: package price {text(row.get('Price_Override'))} vs item price {child['prices'].get(SELLING)}",
				)
			if flag(row.get("Flag_Cost_Override")):
				ex.add(
					STAGE,
					"note",
					"cost override not carried",
					src_id,
					nm,
					f"{child['item_code']}: package cost {text(row.get('Cost_Override'))}",
				)
			if child_serial in planned and comp["component_type"] == "Item" and child["_kind"] != "package":
				ex.add(
					STAGE,
					"note",
					"component has its own accessories",
					src_id,
					nm,
					f"{child['item_code']} is added alone; its accessories are not added",
				)
			if child["ci_system"]:
				systems[child["ci_system"]] += 1
			comps.append(comp)
		ck = key(item.get("category"))
		pkg["system"] = (
			(system_of_cat.get(ck) if ck in system_of_cat else None)
			or system_for(item.get("category"), item.get("type"), item.get("item"))
			or (systems.most_common(1)[0][0] if systems else None)
		)
		own = num(item.get("labor_Time"), 0)
		own_phase = (
			item_by_serial[serial]["ci_default_labor"][0]["phase"]
			if item_by_serial[serial]["ci_default_labor"]
			else None
		)
		if own and own_phase and not pkg["_with_accessories"]:
			pkg["labor"].append(
				{
					"description": f"{own_phase}: {nm}",
					"phase": own_phase,
					"hours": own,
					"basis": "Per Package",
					"skill": skill_for(own_phase),
				}
			)
		if not comps and not pkg["labor"]:
			ex.add(
				STAGE, "skipped", "package with nothing importable", serial, nm, "every component was skipped"
			)
			pkg["_skip"] = True

	# Packages inside packages: insert the inner ones first; break cycles.
	by_name = {p["package_name"]: p for p in planned.values() if not p.get("_skip")}
	order: list[dict] = []
	state: dict[str, int] = {}

	def visit(pkg, path):
		name = pkg["package_name"]
		if state.get(name) == 2:
			return
		state[name] = 1
		for comp in pkg["components"]:
			inner = by_name.get(comp.get("package")) if comp["component_type"] == "Package" else None
			if comp["component_type"] == "Package" and (
				inner is None or state.get(inner["package_name"]) == 1 or len(path) >= 5
			):
				ex.add(
					STAGE,
					"changed",
					"nested package cycle or depth",
					pkg["source_id"],
					name,
					f"'{comp.get('package')}' added as its item instead",
				)
				comp["component_type"] = "Item"
				comp["item"] = plan.code_by_serial[(inner or {}).get("source_id", "")] if inner else None
				comp["package"] = None
				continue
			if inner:
				visit(inner, [*path, name])
		state[name] = 2
		order.append(pkg)

	for pkg in by_name.values():
		visit(pkg, [])
	for pkg in order:
		pkg["components"] = [c for c in pkg["components"] if c.get("item") or c.get("package")]
		pkg.pop("_with_accessories", None)
		pkg.pop("_skip", None)
	plan.packages = order
