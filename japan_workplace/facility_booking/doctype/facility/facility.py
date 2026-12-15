# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class Facility(Document):
	def validate(self):
		if self.approval_by_ringi:
			# The ringi is the approval; approvers on the facility would be a second, conflicting one.
			self.requires_approval = 0
		if self.requires_approval and not (self.approver or self.approver_role or self.managing_department):
			frappe.throw(_("Set an Approver, an Approver Role or a Managing Department when the facility requires approval"))
		if self.available_from and self.available_to and self.available_from >= self.available_to:
			frappe.throw(_("Available To must be later than Available From"))
		if self.restrict_access and not (self.allowed_departments or self.company):
			frappe.throw(_("Set the departments (or the company) that can book this facility"))

	def on_update(self):
		from japan_workplace.facility_booking.access import clear_cache

		clear_cache()
