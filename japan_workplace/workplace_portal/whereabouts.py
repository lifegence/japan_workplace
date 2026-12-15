# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Where a person is now (所在・行動予定): out, in a meeting, on a business trip... with where to and when back.

The person sets it themselves. It is one more source of the group schedule, so it shows wherever the schedule's
whereabouts show: the group schedule, the directory and "Department Today" on the home page. It shows from when it was
set until the end of the day the person comes back (or of the day it was set), so a forgotten one goes away by itself.
"""

import frappe
from frappe import _
from frappe.utils import add_days, get_datetime, getdate, now_datetime

from japan_workplace.schedule.api import _check_role

STATES = ("Out", "In a Meeting", "Business Trip", "Working from Home", "Away from Desk")
FIELDS = ("state", "destination", "back_at", "note")


def _until(row):
	return get_datetime(add_days(getdate(row.back_at or row.set_on), 1))


def entries(people, start, end):
	"""The source for the group schedule (schedule/sources.py)."""
	from japan_workplace.schedule.sources import entry

	found = []
	for r in frappe.get_all(
		"Whereabouts", filters={"user": ("in", people)}, fields=["user", "set_on", *FIELDS]
	):
		if not r.set_on:
			continue
		since, until = get_datetime(r.set_on), _until(r)
		if since < end and until > start:
			found.append(
				entry(
					r.user,
					max(since, start),
					min(until, end),
					"whereabouts",
					busy=False,
					where=(r.state, r.destination, r.back_at),
				)
			)
	return found


def label(where):
	"""e.g. "Out: ACME (back 15:00)", in the viewer's language."""
	state, destination, back_at = where
	text = _(state)
	if destination:
		text = _("{0}: {1}").format(text, destination)
	if back_at:
		back = get_datetime(back_at)
		at = back.strftime("%H:%M") if getdate(back) == getdate() else f"{back.month}/{back.day} {back:%H:%M}"
		text = _("{0} (back {1})").format(text, at)
	return text


@frappe.whitelist()
def get_mine():
	_check_role()
	r = frappe.db.get_value("Whereabouts", frappe.session.user, ["set_on", *FIELDS], as_dict=True)
	if not r or not r.set_on or _until(r) <= now_datetime():
		return None
	return {**{f: r[f] for f in FIELDS}, "label": label((r.state, r.destination, r.back_at))}


@frappe.whitelist(methods=["POST"])
def set_mine(state: str, destination: str | None = None, back_at: str | None = None, note: str | None = None):
	_check_role()
	if state not in STATES:
		frappe.throw(_("Choose where you are"))
	if back_at and get_datetime(back_at) < now_datetime():
		frappe.throw(_("The time you come back has already passed"))
	user = frappe.session.user
	values = {"state": state, "destination": (destination or "").strip()[:140] or None, "back_at": back_at or None,
		"note": (note or "").strip()[:140] or None, "set_on": now_datetime()}  # fmt: skip
	if frappe.db.exists("Whereabouts", user):
		doc = frappe.get_doc("Whereabouts", user)
		doc.update(values)
		doc.save(ignore_permissions=True)
	else:
		frappe.get_doc({"doctype": "Whereabouts", "user": user, **values}).insert(ignore_permissions=True)
	frappe.publish_realtime("list_update", {"doctype": "Whereabouts"}, after_commit=True)
	return get_mine()


@frappe.whitelist(methods=["POST"])
def clear_mine():
	"""Back at one's desk."""
	_check_role()
	if frappe.db.exists("Whereabouts", frappe.session.user):
		frappe.delete_doc("Whereabouts", frappe.session.user, ignore_permissions=True)
	frappe.publish_realtime("list_update", {"doctype": "Whereabouts"}, after_commit=True)
