# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""What people are doing, from every place it is recorded (予定の情報源).

Each source is a function (people, start, end) -> entries and is read only when its app is installed. An entry is
one person's stretch of time with everything known about it. It never leaves the server as it is: `visibility.show`
turns it into what the viewer may see.

Entry fields: person, start, end, all_day, kind, doctype, name, title, location, plus
- busy: counts as taken when looking for a free time;
- tentative: not settled yet (a booking waiting for approval, an optional attendee, an invitation not yet accepted);
- visibility: Event only, the owner's choice.
"""

import frappe
from frappe.utils import add_days, get_datetime, getdate

from japan_workplace.schedule.recurrence import WEEKDAYS, occurrences

EVENT_FIELDS = (
	"name", "owner", "subject", "location", "starts_on", "ends_on", "all_day", "event_type",
	"repeat_this_event", "repeat_on", "repeat_till", *WEEKDAYS, "jw_visibility", "jw_show_as_free",
)  # fmt: skip


def entry(person, start, end, kind, **kw):
	return frappe._dict(
		{
			"person": person, "start": start, "end": end, "kind": kind, "all_day": False, "busy": True, "tentative": False,
			"doctype": None, "name": None, "title": None, "location": None, "visibility": None, **kw,
		}
	)  # fmt: skip


def events(people, start, end):
	"""Frappe events: the owner's, and those of the participants who have not declined.

	Anyone may name a colleague as a participant, so for the participant the event is only an invitation until they
	accept it: it stays tentative on their row."""
	fields = ", ".join(f"e.`{f}`" for f in EVENT_FIELDS)
	period = """e.status = 'Open' and e.starts_on < %(end)s and (
		(e.repeat_this_event = 0 and (e.ends_on > %(start)s or e.starts_on >= %(before)s or (e.all_day = 1 and e.ends_on >= %(before)s)))
		or (e.repeat_this_event = 1 and (e.repeat_till is null or e.repeat_till >= %(repeat_from)s)))"""
	rows = frappe.db.sql(
		f"""select {fields}, e.owner as person, 'Yes' as answer from `tabEvent` e
			where e.owner in %(people)s and {period} and ifnull(e.attending, '') != 'No'
				and not exists (select 1 from `tabEvent Participants` p where p.parent = e.name
					and p.parenttype = 'Event' and p.email = e.owner and p.attending = 'No')
		union
		select {fields}, p.email as person, p.attending as answer from `tabEvent Participants` p join `tabEvent` e on e.name = p.parent
			where p.parenttype = 'Event' and p.email in %(people)s and ifnull(p.attending, '') != 'No' and {period}""",
		{
			"people": people,
			"start": start,
			"end": end,
			# An event without an end lasts an hour and an all-day event ends at midnight of its last day: both are
			# read from the day before and left to `occurrences`.
			"before": add_days(start, -1),
			# A long repeating event may have begun its last occurrence before the period.
			"repeat_from": add_days(getdate(start), -31),
		},
		as_dict=True,
	)
	by_email = {p.lower(): p for p in people}
	found, seen = [], set()
	for e in rows:
		person = by_email.get((e.person or "").lower())
		if not person or (e.name, person) in seen:
			continue
		seen.add((e.name, person))
		invited = person.lower() != (e.owner or "").lower() and e.answer != "Yes"
		for begins, ends in occurrences(e, start, end):
			found.append(
				entry(
					person, begins, ends, "event",
					all_day=bool(e.all_day), busy=not e.jw_show_as_free, tentative=invited, doctype="Event", name=e.name,
					title=e.subject, location=e.location, visibility=e.jw_visibility,
				)
			)  # fmt: skip
	return found


def pending_bookings(people, start, end):
	"""Facility bookings waiting for approval. An approved booking has an Event and comes from there."""
	rows = frappe.db.sql(
		"""select b.name, b.facility, b.title, b.from_datetime, b.to_datetime, b.booked_by, a.user
			from `tabFacility Booking` b left join `tabFacility Booking Attendee` a
				on a.parent = b.name and a.parenttype = 'Facility Booking'
			where b.docstatus = 1 and b.status = 'Pending Approval' and b.from_datetime < %(end)s and b.to_datetime > %(start)s
				and (b.booked_by in %(people)s or a.user in %(people)s)""",
		{"people": people, "start": start, "end": end},
		as_dict=True,
	)
	wanted, found, seen = set(people), [], set()
	for b in rows:
		for person in (b.booked_by, b.user):
			if person in wanted and (b.name, person) not in seen:
				seen.add((b.name, person))
				found.append(
					entry(
						person, b.from_datetime, b.to_datetime, "booking",
						tentative=True, doctype="Facility Booking", name=b.name, title=b.title, location=b.facility,
					)
				)  # fmt: skip
	return found


def meetings(people, start, end):
	"""Internal meetings of EventMeet, which do not create an Event."""
	rows = frappe.db.sql(
		"""select m.name, m.title, m.location, m.starts_at, m.ends_at, m.organizer, a.user, a.optional
			from `tabInternal Meeting` m left join `tabInternal Meeting Attendee` a
				on a.parent = m.name and a.parenttype = 'Internal Meeting'
			where m.status != 'Cancelled' and m.starts_at < %(end)s and m.ends_at > %(start)s
				and (m.organizer in %(people)s or a.user in %(people)s)""",
		{"people": people, "start": start, "end": end},
		as_dict=True,
	)
	optional = {}  # (meeting, person) -> every way they take part is optional
	info = {}
	for m in rows:
		info[m.name] = m
		optional[(m.name, m.organizer)] = False
		if m.user:
			optional[(m.name, m.user)] = optional.get((m.name, m.user), True) and bool(m.optional)
	wanted = set(people)
	return [
		entry(
			person, info[name].starts_at, info[name].ends_at, "meeting",
			busy=not is_optional, tentative=is_optional, doctype="Internal Meeting", name=name,
			title=info[name].title, location=info[name].location,
		)
		for (name, person), is_optional in optional.items()
		if person in wanted
	]  # fmt: skip


def leaves(people, start, end):
	"""Approved leave. Only that the person is off: the leave type and the reason are not even read."""
	found = []
	for person, r in _by_employee("Leave Application", {"docstatus": 1, "status": "Approved"}, [], people, start, end):
		for day in _each_day(r, start, end):
			half = bool(r.half_day) and (r.half_day_date or r.from_date) == day
			# Which half is not recorded, so a half day is shown but does not take the day.
			found.append(_whole_day(person, day, "half_leave" if half else "leave", busy=not half))
	return found


def attendance_requests(people, start, end):
	"""Working from home and out on duty: where the person is, not whether they are free."""
	found = []
	for person, r in _by_employee("Attendance Request", {"docstatus": 1}, ["reason"], people, start, end):
		kind = {"Work From Home": "home", "On Duty": "duty"}.get(r.reason)
		if kind:
			found.extend(_whole_day(person, day, kind, busy=False) for day in _each_day(r, start, end))
	return found


def _by_employee(doctype, filters, fields, people, start, end):
	employees = dict(
		frappe.get_all("Employee", filters={"user_id": ("in", people)}, fields=["name", "user_id"], as_list=True)
	)
	if not employees:
		return
	for r in frappe.get_all(
		doctype,
		filters={
			**filters,
			"employee": ("in", list(employees)),
			"from_date": ("<", end),
			"to_date": (">=", getdate(start)),
		},
		fields=["employee", "from_date", "to_date", "half_day", "half_day_date", *fields],
	):
		yield employees[r.employee], r


def _each_day(row, start, end):
	day = max(row.from_date, getdate(start))
	while day <= row.to_date and get_datetime(day) < end:
		yield day
		day = getdate(add_days(day, 1))


def _whole_day(person, day, kind, busy):
	return entry(person, get_datetime(day), get_datetime(add_days(day, 1)), kind, all_day=True, busy=busy)


# (label, function, DocType that must exist). The label names the source when it could not be read.
SOURCES = (
	("Events", events, None),
	("Facility Bookings", pending_bookings, None),
	("Internal Meetings", meetings, "Internal Meeting"),
	("Leave", leaves, "Leave Application"),
	("Attendance Requests", attendance_requests, "Attendance Request"),
	("Whereabouts", lambda people, start, end: _whereabouts(people, start, end), None),
)


def _whereabouts(people, start, end):
	from japan_workplace.workplace_portal.whereabouts import entries

	return entries(people, start, end)


def read(people, start, end, only=None):
	"""Entries of these users in the period, and the labels of the sources that failed. `only`: labels of the
	sources to read.

	One broken source must not hide the rest, but the caller has to say so: without the meetings, a person in a
	meeting looks free."""
	people = sorted({p for p in people if p})
	start, end = get_datetime(start), get_datetime(end)
	if not people or start >= end:
		return [], []
	found, failed = [], []
	for label, source, doctype in SOURCES:
		if (only and label not in only) or (doctype and not frappe.db.exists("DocType", doctype)):
			continue
		try:
			found.extend(source(people, start, end))
		except Exception:
			frappe.log_error(title=f"Group schedule: could not read {label}")
			failed.append(label)
	found.sort(key=lambda e: (e.person, e.start, e.end, e.name or ""))
	return found, failed
