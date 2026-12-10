# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

"""Technician web app: /tech (mobile first, no Desk). Data comes from api/tech.py."""

import os

import frappe

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/tech"
		raise frappe.Redirect
	context.no_cache = 1
	context.csrf_token = frappe.sessions.get_csrf_token()
	context.full_name = frappe.utils.get_fullname()
	public = frappe.get_app_path("cascade_integration", "public")
	context.asset_version = int(
		max(os.path.getmtime(os.path.join(public, p)) for p in ("js/tech_app.js", "css/tech_app.css"))
	)
	return context
