# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class CIImportRun(Document):
	def validate(self):
		if not any(self.get(f"import_{s}") for s in ("catalog", "customers", "projects", "invoices")):
			frappe.throw(_("Tick at least one of Catalog, Customers, Projects or Invoice History."))
		if self.source_file and not self.source_file.lower().endswith(".zip"):
			frappe.throw(_("Attach the zip made by the prepare step."))
