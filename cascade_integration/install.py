# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Install and migrate: custom fields, then the starting systems and phases."""

import frappe

from cascade_integration.setup.custom_fields import setup_custom_fields

# Systems from the build plan. Cascade can add, rename or disable them.
SYSTEMS = [
	("Audio", "AUD"),
	("Video", "VID"),
	("Network", "NET"),
	("Control", "CTL"),
	("Lighting Control", "LTG"),
	("Security", "SEC"),
	("Surveillance", "CAM"),
	("Shades", "SHD"),
	("Electrical", "ELE"),
	("Infrastructure", "INF"),
]

# Labor phases from the build plan, with the service item that bills each one.
PHASES = [
	("Pre-wire", "LAB-PREWIRE", 0),
	("Trim", "LAB-TRIM", 0),
	("Install", "LAB-INSTALL", 0),
	("Programming", "LAB-PROGRAM", 0),
	("Commissioning", "LAB-COMMISSION", 0),
	("Project Management", "LAB-PM", 0),
	("Electrical", "LAB-ELECTRICAL", 1),
]


def after_install():
	setup_custom_fields()
	seed_masters()


def after_migrate():
	setup_custom_fields()
	seed_masters()


def seed_masters():
	# One Activity Type per phase, so time logged on a task is costed by phase.
	for name, _item, _licensed in PHASES:
		if not frappe.db.exists("Activity Type", name):
			frappe.get_doc({"doctype": "Activity Type", "activity_type": name}).insert(
				ignore_permissions=True
			)
	for i, (name, abbr) in enumerate(SYSTEMS, 1):
		if not frappe.db.exists("CI System", name):
			frappe.get_doc(
				{"doctype": "CI System", "system_name": name, "abbreviation": abbr, "sort_order": i}
			).insert(ignore_permissions=True)
	for i, (name, _item, licensed) in enumerate(PHASES, 1):
		if not frappe.db.exists("CI Phase", name):
			frappe.get_doc(
				{
					"doctype": "CI Phase",
					"phase_name": name,
					"sort_order": i * 10,
					"requires_license": licensed,
				}
			).insert(ignore_permissions=True)
