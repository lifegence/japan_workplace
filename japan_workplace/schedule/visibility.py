# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""What a colleague may see of an entry (同僚への見せ方).

This is the only way out for entries of `sources.read`: the group schedule, the search for a free time, the home
page, the directory and the AI agent's reports all go through `show`. It builds a new dict with the fields the viewer
may have. What is hidden is not sent at all, so no screen can show it by mistake.

- People who can open the document (owner, participants, shared with, public) see the title and get the link.
- Colleagues see the title and the place only if the owner, or else the site default, allows it. They get no link.
- A booking waiting for approval shows the facility to those who may use it, not the purpose.
- Otherwise they see "Busy". Leave is "Day Off", without the type.
- System Managers see what a colleague sees. They can still open the document itself.
"""

import frappe
from frappe import _

from japan_workplace.facility_booking.access import can_use
from japan_workplace.org import user_departments_and_company

SHOW_TITLE = "Show Title"
BUSY_ONLY = "Busy Only"


def default_visibility():
	value = frappe.get_cached_doc("Japan Workplace Settings").get("schedule_visibility")
	return value if value == SHOW_TITLE else BUSY_ONLY


def show(entries, viewer=None):
	viewer = viewer or frappe.session.user
	opened = _openable(entries, viewer)
	default = default_visibility()
	facilities = {e.location for e in entries if e.kind == "booking"}
	usable = {f for f in facilities if can_use(f, viewer)}
	return [_show(e, (e.doctype, e.name) in opened, default, usable) for e in entries]


def _show(e, can_open, default, usable_facilities):
	out = frappe._dict(
		person=e.person, start=e.start, end=e.end, all_day=e.all_day, busy=e.busy, tentative=e.tentative, kind=e.kind
	)
	if e.kind in ("leave", "half_leave", "home", "duty"):
		out.label = {
			"leave": _("Day Off"),
			"half_leave": _("Half Day Off"),
			"home": _("Working from Home"),
			"duty": _("Out on Duty"),
		}[e.kind]
	elif e.kind == "whereabouts":
		from japan_workplace.workplace_portal.whereabouts import label

		out.label = label(e.where)
	elif can_open:
		out.update(label=e.title, location=e.location, doctype=e.doctype, name=e.name)
	elif e.kind == "booking":
		# Who has asked for a facility is already public to those who may use it; what for is not shown here.
		out.label = e.location if e.location in usable_facilities else _("Busy")
	elif (e.visibility or default) == SHOW_TITLE:
		out.update(label=e.title, location=e.location)
	else:
		out.label = _("Busy")
	return out


def _openable(entries, viewer):
	"""(doctype, name) of the entries the viewer may open, by the rules of each DocType."""
	names = {}
	for e in entries:
		if e.name:
			names.setdefault(e.doctype, set()).add(e.name)
	found = set()
	if events := names.get("Event"):
		found |= {("Event", n) for n in _open_events(list(events), viewer)}
	for doctype, child, owners in (
		("Facility Booking", "Facility Booking Attendee", ("owner", "booked_by")),
		("Internal Meeting", "Internal Meeting Attendee", ("owner", "organizer")),
	):
		if wanted := names.get(doctype):
			for field in owners:
				found |= {(doctype, n) for n in frappe.get_all(doctype, {"name": ("in", wanted), field: viewer}, pluck="name")}
			attended = {"parent": ("in", wanted), "parenttype": doctype, "user": viewer}
			found |= {(doctype, n) for n in frappe.get_all(child, attended, pluck="parent")}
	return found


def _open_events(names, viewer):
	return frappe.db.sql_list(
		"""select e.name from `tabEvent` e where e.name in %(names)s and (
			e.owner = %(viewer)s or e.event_type = 'Public'
			or exists (select 1 from `tabEvent Participants` p
				where p.parent = e.name and p.parenttype = 'Event' and p.email = %(viewer)s)
			or exists (select 1 from `tabDocShare` s
				where s.share_doctype = 'Event' and s.share_name = e.name and s.`read` = 1
					and (s.user = %(viewer)s or s.everyone = 1)))""",
		{"names": names, "viewer": viewer},
	)


def visible_people(users, viewer=None):
	"""Those of `users` whose schedule the viewer may look at: themselves, and the active employees of their own
	company, or of every company when the setting says so. Keeps the order."""
	viewer = viewer or frappe.session.user
	users = list(dict.fromkeys(u for u in users if u))
	filters = {"user_id": ("in", users or [""]), "status": "Active"}
	if not frappe.get_cached_doc("Japan Workplace Settings").get("show_other_companies"):
		company = user_departments_and_company(viewer)[1]
		if not company:
			return [u for u in users if u == viewer]
		filters["company"] = company
	allowed = set(frappe.get_all("Employee", filters=filters, pluck="user_id"))
	enabled = set(frappe.get_all("User", filters={"name": ("in", list(allowed) or [""]), "enabled": 1}, pluck="name"))
	return [u for u in users if u == viewer or u in enabled]


def schedule_of(users, start, end, viewer=None, only=None):
	"""Entries the viewer may see of the people they may look at, and the labels of the sources that failed."""
	from japan_workplace.schedule import sources

	viewer = viewer or frappe.session.user
	entries, failed = sources.read(visible_people(users, viewer), start, end, only)
	return show(entries, viewer), failed
