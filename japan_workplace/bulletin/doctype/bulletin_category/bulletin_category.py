# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Bulletin Category (掲示のカテゴリー): who can post in it, and who approves its posts."""

import frappe
from frappe import _
from frappe.model.document import Document

from japan_workplace.ringi.doctype.ringi.ringi import delegates_of

MANAGER_ROLES = {"Bulletin Manager", "System Manager"}


class BulletinCategory(Document):
	def validate(self):
		if not self.requires_approval:
			self.approver = self.approver_role = None
		elif not (self.approver or self.approver_role):
			frappe.throw(_("Set an approver or an approver role"))


def is_manager(user=None):
	user = user or frappe.session.user
	return user == "Administrator" or bool(set(frappe.get_roles(user)) & MANAGER_ROLES)


def can_post(category, user=None):
	user = user or frappe.session.user
	writers = {r.role for r in category.writers}
	return not writers or is_manager(user) or bool(writers & set(frappe.get_roles(user)))


def approvers_of(category, sender=None):
	"""Enabled users who may approve a post of the category, with those who stand in for them. Never the sender, nor
	someone who would stand in for the sender."""
	users = set()
	if category.approver:
		users.add(category.approver)
	if category.approver_role:
		users.update(frappe.get_all("Has Role", filters={"role": category.approver_role, "parenttype": "User"}, pluck="parent"))
	users.discard(sender)
	for approver in list(users):
		users.update(delegates_of(approver, None, exclude=sender))
	return set(frappe.get_all("User", filters={"enabled": 1, "name": ("in", list(users) or [""])}, pluck="name")) - {sender}


def categories_to_approve(user):
	"""Names of the categories whose waiting posts the user may read."""
	return [
		name
		for name in frappe.get_all("Bulletin Category", filters={"requires_approval": 1}, pluck="name")
		if user in approvers_of(frappe.get_cached_doc("Bulletin Category", name))
	]


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def category_query(doctype, txt, searchfield, start, page_len, filters):
	"""Categories the user can post in, for the form."""
	rows = []
	for name in frappe.get_all(
		"Bulletin Category", filters={"disabled": 0, "name": ("like", f"%{txt}%")}, pluck="name", order_by="sequence asc, name asc"
	):
		category = frappe.get_cached_doc("Bulletin Category", name)
		if can_post(category):
			rows.append((name, category.description or (_("Requires Approval") if category.requires_approval else "")))
	return rows[int(start) : int(start) + int(page_len)]
