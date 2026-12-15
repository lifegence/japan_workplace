# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from japan_workplace.workplace_portal.layout import LIST, HomeLayout

MAX_PARTS = 30
MAX_LINKS = 60


class WorkplacePersonalPage(HomeLayout, Document):
	"""The personal page as its owner arranged it. Made and changed only through `workplace_portal.personal`."""

	def validate(self):
		if len(self.parts) > MAX_PARTS or len(self.links) > MAX_LINKS:
			frappe.throw(_("At most {0} parts and {1} links can be placed").format(MAX_PARTS, MAX_LINKS))
		self.validate_layout()
		for row in self.parts:
			if row.part == LIST and not frappe.has_permission(row.document_type, "read", user=self.user):
				frappe.throw(_("Row {0}: you may not read {1}").format(row.idx, _(row.document_type)), frappe.PermissionError)
