# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""A phone message (電話メモ) taken for a colleague.

Who called and what for is between the person it is for and the one who took it: no one else reads it, not even the
same department. The one who took it may correct it until it is read; the person it is for only marks it read or done.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from japan_workplace.notify import notify_user
from japan_workplace.person_name import full_name

KEPT_FOR_RECIPIENT = ("for_user", "caller", "caller_company", "phone", "request", "received_at", "message")


class PhoneMessage(Document):
	def before_insert(self):
		self.taken_by = frappe.session.user
		self.status = "Unread"
		self.received_at = self.received_at or now_datetime()

	def validate(self):
		if not frappe.db.get_value("User", self.for_user, "enabled"):
			frappe.throw(_("{0} cannot receive messages").format(self.for_user))
		self.for_name = full_name(self.for_user)
		self.taken_by_name = full_name(self.taken_by)
		self.caller = (self.caller or "").strip()
		self.title = f"{self.caller} ({self.caller_company})" if self.caller_company else self.caller
		if not self.is_new():
			self.check_change()

	def check_change(self):
		before = self.get_doc_before_save()
		user = frappe.session.user
		if not before or "System Manager" in frappe.get_roles(user):
			return
		changed = [f for f in KEPT_FOR_RECIPIENT if self.get(f) != before.get(f)]
		if changed and not (user == self.taken_by and before.status == "Unread"):
			frappe.throw(
				_("Only the one who took the message can correct it, and only until it is read"),
				frappe.PermissionError,
			)

	def after_insert(self):
		notify_user(self, self.for_user, "Phone message: {0}")


@frappe.whitelist(methods=["POST"])
def mark(name: str, status: str):
	"""The person it is for marks it opened or done."""
	if status not in ("Opened", "Done", "Unread"):
		frappe.throw(_("Unknown status"))
	doc = frappe.get_doc("Phone Message", name)
	if doc.for_user != frappe.session.user:
		frappe.throw(_("Only the person the message is for can mark it"), frappe.PermissionError)
	if doc.status != status:
		doc.db_set("status", status, notify=True)
	return doc.status


def has_permission(doc, ptype="read", user=None):
	user = user or frappe.session.user
	if "System Manager" in frappe.get_roles(user):
		return True
	if ptype == "create":
		return True
	if ptype in ("write", "submit", "cancel", "delete", "amend"):
		return user == doc.taken_by and doc.status == "Unread" if ptype == "write" else False
	return user in (doc.for_user, doc.taken_by, doc.owner)


def get_permission_query_conditions(user=None):
	user = user or frappe.session.user
	if "System Manager" in frappe.get_roles(user):
		return ""
	u = frappe.db.escape(user)
	return f"(`tabPhone Message`.for_user = {u} or `tabPhone Message`.taken_by = {u} or `tabPhone Message`.owner = {u})"
