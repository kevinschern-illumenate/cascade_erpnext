# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Location tree helpers: create a site with rooms in one call, list a site's rooms."""

import frappe
from frappe import _


@frappe.whitelist(methods=["POST"])
def add_children(parent: str, names: str | list, location_type: str = "Room") -> list[str]:
	"""Create one child location per name (a newline-separated string or a list)."""
	frappe.has_permission("CI Location", "create", throw=True)
	if isinstance(names, str):
		names = [n.strip() for n in names.splitlines()]
	created = []
	for name in [n for n in names if n]:
		doc = frappe.get_doc(
			{
				"doctype": "CI Location",
				"location_name": name,
				"location_type": location_type,
				"parent_ci_location": parent,
			}
		).insert()
		created.append(doc.name)
	return created


def create_tree(site_name: str, customer: str | None, tree: dict, address: str | None = None) -> str:
	"""Create a site and its nested children from ``{"Main Floor": {"Kitchen": {}, ...}}``.

	Leaves are Rooms; nodes with children are Floors at the first level and Areas below.
	Existing nodes are reused, so it is safe to run twice.
	"""

	def ensure(name, location_type, parent=None, **extra):
		existing = frappe.db.get_value(
			"CI Location", {"location_name": name, "parent_ci_location": parent or ("is", "not set")}, "name"
		)
		if existing:
			return existing
		return (
			frappe.get_doc(
				{
					"doctype": "CI Location",
					"location_name": name,
					"location_type": location_type,
					"parent_ci_location": parent,
					**extra,
				}
			)
			.insert()
			.name
		)

	site = ensure(site_name, "Site", None, customer=customer, address=address)

	def walk(node: dict, parent: str, depth: int):
		for name, children in node.items():
			if children:
				loc = ensure(name, "Floor" if depth == 0 else "Area", parent)
				walk(children, loc, depth + 1)
			else:
				ensure(name, "Room", parent)

	walk(tree, site, 0)
	return site


@frappe.whitelist()
def site_locations(site: str) -> list[dict]:
	"""Every location under ``site`` (the site included), in tree order."""
	lft, rgt = frappe.db.get_value("CI Location", site, ["lft", "rgt"]) or (None, None)
	if lft is None:
		frappe.throw(_("Location {0} was not found.").format(site))
	return frappe.get_list(
		"CI Location",
		filters={"lft": [">=", lft], "rgt": ["<=", rgt]},
		fields=["name", "location_name", "location_type", "is_group", "parent_ci_location"],
		order_by="lft",
	)
