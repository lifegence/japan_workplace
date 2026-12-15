# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class RingiRouteTemplate(Document):
	def validate(self):
		if flt(self.max_amount) and flt(self.max_amount) < flt(self.min_amount):
			frappe.throw(_("Amount Up To must be at least Amount From"))
		for row in self.steps:
			if row.step_no < 1:
				frappe.throw(_("Row {0}: Step No must be 1 or more").format(row.idx))
			if row.approver_source == "User" and not row.user:
				frappe.throw(_("Row {0}: select the user").format(row.idx))
			if row.approver_source == "Role" and not row.role:
				frappe.throw(_("Row {0}: select the role").format(row.idx))
			if row.approver_source in ("Superior", "Department Head") and (row.level or 0) < 1:
				row.level = 1
		groups = {}
		for row in self.steps:
			groups.setdefault(row.step_no, set()).add(row.group_rule or "All")
		for no, rules in groups.items():
			if len(rules) > 1:
				frappe.throw(_("Step {0}: all rows of a step must have the same Completion").format(no))
