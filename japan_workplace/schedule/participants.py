# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Telling the participants of an event (参加者への共有と通知).

Frappe lets a participant open an event but does not put it in their calendar or tell them. With "Share with
Participants and Notify" on the event both are done, whoever makes it: the group schedule, the standard form or the
AI agent. Events without it are left exactly as Frappe treats them.
"""

import frappe

from japan_workplace import notify

MESSAGE = "You were added to a schedule: {0}"


def validate(doc, method=None):
	"""The schedule and Frappe's own permission find a participant by e-mail. For a user it is the user ID, but
	Frappe looks for a Contact and leaves it empty when there is none."""
	for p in doc.get("event_participants") or []:
		if p.reference_doctype == "User" and not p.email:
			p.email = p.reference_docname


def _users(doc):
	named = [p.reference_docname for p in doc.get("event_participants") or [] if p.reference_doctype == "User"]
	if not named:
		return []
	enabled = frappe.get_all("User", filters={"name": ("in", named), "enabled": 1, "user_type": "System User"}, pluck="name")
	return [u for u in dict.fromkeys(named) if u in enabled and u != doc.owner]


def on_update(doc, method=None):
	if not doc.get("jw_notify_participants"):
		return
	before = doc.get_doc_before_save()
	told = set(_users(before)) if before and before.get("jw_notify_participants") else set()
	now = _users(doc)
	for user in now:
		if user not in told:
			# The Desk calendar lists owned, public and shared events, not those one only takes part in.
			frappe.share.add_docshare(
				"Event", doc.name, user, read=1, notify=0, flags={"ignore_share_permission": True}
			)
			notify.notify_user(doc, user, MESSAGE)
	for user in told - set(now):
		frappe.share.remove("Event", doc.name, user, flags={"ignore_permissions": True, "ignore_share_permission": True})
