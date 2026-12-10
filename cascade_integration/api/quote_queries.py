# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Link-field search: only the locations inside the quote's job site."""

import frappe


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def locations_in_site(doctype, txt, searchfield, start, page_len, filters):
	site = (filters or {}).get("site")
	bounds = frappe.db.get_value("CI Location", site, ["lft", "rgt"]) if site else None
	if not bounds:
		return []
	lft, rgt = bounds
	return frappe.db.sql(
		"""select name, location_type from `tabCI Location`
		where lft >= %(lft)s and rgt <= %(rgt)s and name like %(txt)s
		order by lft limit %(start)s, %(page_len)s""",
		{"lft": lft, "rgt": rgt, "txt": f"%{txt}%", "start": start, "page_len": page_len},
	)
