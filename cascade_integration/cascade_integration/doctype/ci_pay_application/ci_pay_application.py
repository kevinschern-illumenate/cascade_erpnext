# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from cascade_integration.api import billing


class CIPayApplication(Document):
	def validate(self):
		billing.validate(self)

	def on_submit(self):
		billing.on_submit(self)

	def on_cancel(self):
		billing.on_cancel(self)
