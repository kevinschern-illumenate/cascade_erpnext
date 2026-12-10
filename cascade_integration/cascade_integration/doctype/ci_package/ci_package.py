# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from cascade_integration.cascade_integration.package_engine import PackageError


class CIPackage(Document):
	def validate(self):
		for row in self.components:
			if row.component_type == "Package":
				row.item = None
				if row.package == self.name:
					frappe.throw(_("Row {0}: a package cannot include itself.").format(row.idx))
			else:
				row.package = None
		if self.is_new() and not self.components:
			return
		from cascade_integration.api.packages import summarize_package

		try:
			summary = summarize_package(self)
		except PackageError as e:
			frappe.throw(str(e))
		self.update(summary)
