# Copyright (c) 2026, Cascade Integration and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import nowdate

from cascade_integration.api import change_order


class CIChangeOrder(Document):
	def validate(self):
		change_order.calculate(self)
		if self.status in (None, "", "Approved", "Cancelled"):
			self.status = "Draft"

	def before_submit(self):
		if not self.approved_by:
			frappe.throw(_("Record who approved the change (Approved By) before submitting."))
		if not self.items and not self.tasks:
			frappe.throw(_("The change order has no lines or tasks."))
		self.approved_on = self.approved_on or nowdate()
		self.status = "Approved"

	def on_submit(self):
		change_order.apply(self)

	def before_cancel(self):
		frappe.throw(
			_(
				"An approved change order has already changed the Sales Order. Make a new change order that reverses it instead."
			)
		)
