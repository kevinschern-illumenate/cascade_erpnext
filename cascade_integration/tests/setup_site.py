# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Finish the ERPNext setup wizard without the browser, for CI and local test sites only."""

import frappe


def complete_setup_wizard():
	if frappe.db.get_value("Company", {}, "name"):
		return
	from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

	setup_complete(
		{
			"language": "English",
			"country": "United States",
			"timezone": "America/Los_Angeles",
			"currency": "USD",
			"full_name": "Test Admin",
			"email": "test.admin@example.com",
			"password": "admin",
			"company_name": "Cascade Test",
			"company_abbr": "CT",
			"chart_of_accounts": "Standard",
			"fy_start_date": f"{frappe.utils.nowdate()[:4]}-01-01",
			"fy_end_date": f"{frappe.utils.nowdate()[:4]}-12-31",
			"setup_demo": 0,
		}
	)
	frappe.db.commit()
