# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from japan_workplace.person_name import update_existing as update_existing_names


class JapanWorkplaceSettings(Document):
	def on_update(self):
		if self.has_value_changed("family_name_first"):
			update_existing_names()

	def validate(self):
		if not self.notify_via_raven:
			return
		if "raven" not in frappe.get_installed_apps():
			frappe.throw(_("The raven app is not installed on this site"))
		if not self.raven_bot or not frappe.db.exists("Raven Bot", self.raven_bot):
			frappe.throw(_("Select an existing Raven Bot"))
