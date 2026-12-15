# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document

AMOUNT_TYPES = ("Currency", "Float", "Int")


class RingiRequirement(Document):
	def validate(self):
		meta = frappe.get_meta(self.document_type)
		if not meta.is_submittable:
			frappe.throw(_("{0} is not a submittable document type").format(self.document_type))
		if self.document_type == "Ringi":
			frappe.throw(_("A ringi cannot require a ringi"))
		if self.amount_field:
			df = meta.get_field(self.amount_field)
			if not df or df.fieldtype not in AMOUNT_TYPES:
				frappe.throw(_("{0} has no amount field {1}").format(self.document_type, self.amount_field))

	def on_change(self):
		frappe.cache.delete_value("ringi_requirements")

	def on_trash(self):
		frappe.cache.delete_value("ringi_requirements")
