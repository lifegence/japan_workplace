# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from japan_workplace.workplace_portal.layout import HomeLayout


class WorkplaceHomeLayout(HomeLayout, Document):
	def validate(self):
		self.validate_layout()
		if self.cards and "Figures" not in {row.part for row in self.parts}:
			frappe.msgprint(_("The number cards are not shown until the part Figures is added"), alert=True)
