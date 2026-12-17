# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Telling the participants of an event (参加者への共有と通知).

Frappe lets a participant open an event but does not put it in their calendar or tell them. With "Share with
Participants and Notify" on the event both are done, whoever makes it: the group schedule, the standard form or the
AI agent. Events without it are left exactly as Frappe treats them.

Being named is an invitation, not a commitment: the event is tentative on the participant's row until they accept it
(`respond`), and declining takes it off their schedule and their calendar.
"""

import frappe
from frappe import _

from japan_workplace import notify

MESSAGE = "You were added to a schedule: {0}"
ANSWERS = ("Yes", "Maybe", "No")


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


@frappe.whitelist(methods=["POST"])
def respond(event: str, attending: str):
	"""The participant's own answer to an invitation: Yes, Maybe or No. No one can answer for someone else."""
	if attending not in ANSWERS:
		frappe.throw(_("Answer Yes, Maybe or No"))
	user = frappe.session.user
	rows = frappe.get_all(
		"Event Participants",
		filters={"parent": event, "parenttype": "Event", "parentfield": "event_participants", "email": user},
		pluck="name",
	)
	if not rows:
		frappe.throw(_("You are not a participant of this schedule"), frappe.PermissionError)
	for row in rows:
		frappe.db.set_value("Event Participants", row, "attending", attending)
	flags = {"ignore_permissions": True, "ignore_share_permission": True}
	if attending == "No":
		frappe.share.remove("Event", event, user, flags=flags)
	elif frappe.db.get_value("Event", event, "jw_notify_participants"):
		frappe.share.add_docshare("Event", event, user, read=1, notify=0, flags=flags)
	return attending
