# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Schedule Group (予定のグループ): people looked at together in the group schedule. Private to its owner unless shared;
only the owner changes it. Being in a group shows nothing more of a person: `visibility` still decides that."""

import frappe
from frappe import _
from frappe.model.document import Document

from japan_workplace.rights import stored

MAX_MEMBERS = 50


class ScheduleGroup(Document):
	def validate(self):
		seen = set()
		for row in list(self.members):
			if row.user in seen:
				self.remove(row)
			seen.add(row.user)
		for i, row in enumerate(self.members):
			row.idx = i + 1
		if len(self.members) > MAX_MEMBERS:
			frappe.throw(_("A group can have at most {0} members").format(MAX_MEMBERS))


def _is_manager(user):
	return user == "Administrator" or "System Manager" in frappe.get_roles(user)


def has_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	now = stored(doc, "owner", "shared")
	if doc.is_new() or user == now.owner or _is_manager(user):
		return True
	return bool(now.shared) and ptype in ("read", "select", "print", "report", "export", None)


def get_permission_query_conditions(user=None):
	user = user or frappe.session.user
	if _is_manager(user):
		return ""
	return f"(`tabSchedule Group`.owner = {frappe.db.escape(user)} or `tabSchedule Group`.shared = 1)"
