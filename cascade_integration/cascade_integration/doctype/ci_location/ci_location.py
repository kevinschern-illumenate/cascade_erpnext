# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Location tree per job: Site > Building > Floor > Room (or Area, Rack).

Every quote line carries a location, so a quote can total by room. The record name is
the readable path ("Henderson Residence / Main Floor / Kitchen") so links read well on
quote lines and in reports without a title lookup.
"""

import frappe
from frappe import _
from frappe.utils.nestedset import NestedSet

SEPARATOR = " / "
GROUP_TYPES = {"Site", "Building", "Floor"}


class CILocation(NestedSet):
	nsm_parent_field = "parent_ci_location"

	def autoname(self):
		self.name = self._path()[:140]

	def validate(self):
		if self.location_type == "Site" and self.parent_ci_location:
			frappe.throw(_("A Site is the top of a location tree and cannot have a parent."))
		if self.location_type != "Site" and not self.parent_ci_location:
			frappe.throw(
				_("Pick the parent location (the site, building or floor this {0} is in).").format(
					self.location_type
				)
			)
		if self.location_type in GROUP_TYPES:
			self.is_group = 1
		if self.parent_ci_location and not self.customer:
			self.customer = frappe.db.get_value("CI Location", self.parent_ci_location, "customer")
		self.full_path = self._path()
		self.short_path = (
			self.full_path.split(SEPARATOR, 1)[1] if SEPARATOR in self.full_path else self.full_path
		)

	def _path(self):
		if not self.parent_ci_location:
			return self.location_name
		parent_path = (
			frappe.db.get_value("CI Location", self.parent_ci_location, "full_path")
			or self.parent_ci_location
		)
		return f"{parent_path}{SEPARATOR}{self.location_name}"


def get_site(location: str | None) -> str | None:
	"""The Site at the root of ``location``'s tree."""
	if not location:
		return None
	lft, rgt = frappe.db.get_value("CI Location", location, ["lft", "rgt"]) or (None, None)
	if lft is None:
		return None
	return frappe.db.get_value(
		"CI Location",
		{"lft": ["<=", lft], "rgt": [">=", rgt], "location_type": "Site"},
		"name",
	)


@frappe.whitelist()
def get_children(doctype, parent=None, customer=None, is_root=False, **kwargs):
	"""Tree view children, optionally limited to one customer's sites."""
	filters = [["docstatus", "<", 2]]
	if parent and parent != "All Locations" and not frappe.utils.cint(is_root):
		filters.append(["parent_ci_location", "=", parent])
	else:
		filters.append(["ifnull(`parent_ci_location`, '')", "=", ""])
	if customer:
		filters.append(["customer", "=", customer])
	return frappe.get_list(
		"CI Location",
		fields=["name as value", "location_name as title", "is_group as expandable", "location_type"],
		filters=filters,
		order_by="lft",
	)
