# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Looking for a time when people, and if wanted a facility, are free (空き時間の検索).

Schedules are read through `schedule_of`, so nothing more than "busy" is known here: no title can reach the result.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, get_time, getdate, now_datetime

from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import HOLDING_STATES, peak_quantity
from japan_workplace.schedule.visibility import schedule_of, visible_people

MAX_PEOPLE = 20
MAX_DAYS = 14
MAX_RESULTS = 20
STEP = 30
MINUTES = (15, 8 * 60)
WORKING_HOURS = (9 * 60, 18 * 60)


def search(
	required, optional=None, minutes=60, from_date=None, to_date=None, from_time=None, to_time=None, skip_lunch=1,
	facility_type=None, capacity=None, after=None,
):  # fmt: skip
	"""Up to 20 times, earliest first, when every required person is free. The viewer is required unless listed as
	optional, because they own what is made from the result.

	`busy` of a slot is empty, except when there is no such time at all: then the slots are those that only one
	required person cannot make, and `busy` names them (`almost`). `after` continues from the last slot shown."""
	from japan_workplace.schedule.api import _people

	viewer = frappe.session.user
	required = list(dict.fromkeys(required))
	optional = [u for u in dict.fromkeys(optional or []) if u not in required]
	if viewer not in required and viewer not in optional:
		required.insert(0, viewer)
	everyone = [*required, *optional]
	if len(everyone) > MAX_PEOPLE:
		frappe.throw(_("At most {0} people, you included").format(MAX_PEOPLE))
	if hidden := set(everyone) - set(visible_people(everyone, viewer)):
		# Left out silently they would look free.
		frappe.throw(_("You cannot look at the schedules of: {0}").format(", ".join(sorted(hidden))), frappe.PermissionError)
	minutes = cint(minutes)
	if not MINUTES[0] <= minutes <= MINUTES[1]:
		frappe.throw(_("The length must be from {0} to {1} minutes").format(*MINUTES))
	first, last = _period(from_date, to_date)
	windows = _windows(from_time, to_time, cint(skip_lunch))
	if not any(b - a >= minutes for a, b in windows):
		frappe.throw(_("{0} minutes do not fit between these hours. Widen them, or include the lunch break.").format(minutes))

	entries, failed = schedule_of(everyone, first, add_days(last, 1), viewer)
	taken = {u: [] for u in everyone}
	half_days = {}
	for e in entries:
		if e.busy:
			taken[e.person].append((e.start, e.end))
		elif e.kind == "half_leave":
			half_days.setdefault(getdate(e.start), set()).add(e.person)
	wants_facility = bool(facility_type or cint(capacity))
	rooms = _Facilities(facility_type, capacity, first, last) if wants_facility else None
	names = {u: p.full_name for u, p in _people(everyone).items()}
	dates = [getdate(add_days(first, i)) for i in range((last - first).days + 1)]
	off = days_off(viewer, dates)
	now, after = now_datetime(), get_datetime(after) if after else None

	good, near, no_facility = [], [], False
	for start, end in _starts([d for d in dates if d not in off], windows, minutes):
		if start < now or (after and start <= after):
			continue
		busy = [u for u in everyone if any(s < end and e > start for s, e in taken[u])]
		missing = [u for u in required if u in busy]
		if len(missing) > 1:
			continue
		free = rooms.free(start, end) if rooms else []
		if wants_facility and not free:
			no_facility = no_facility or not missing
			continue
		half = half_days.get(start.date(), ())
		(near if missing else good).append(
			{
				"start": str(start),
				"end": str(end),
				"busy": [names[u] for u in missing],
				"optional_busy": [names[u] for u in optional if u in busy],
				"half_day": [names[u] for u in everyone if u in half],
				"facilities": free,
			}
		)
		if len(good) > MAX_RESULTS:
			break
	slots = good or near
	warnings = []
	if failed:
		warnings.append(_("Could not read: {0}. Someone who looks free may be busy.").format(", ".join(_(f) for f in failed)))
	if not good and no_facility:
		warnings.append(_("Everyone required is free at some times, but no facility that fits is."))
	return {
		"slots": slots[:MAX_RESULTS],
		"more": len(slots) > MAX_RESULTS,
		"almost": bool(near and not good),
		"warnings": warnings,
		"required": [{"user": u, "full_name": names[u]} for u in required],
		"optional": [{"user": u, "full_name": names[u]} for u in optional],
		"from_date": str(first),
		"to_date": str(last),
	}


def _period(from_date, to_date):
	today = getdate()
	first = max(getdate(from_date) if from_date else today, today)
	last = getdate(to_date) if to_date else getdate(add_days(first, 6))
	if last < first:
		frappe.throw(_("The period is over, or its end is before its start"))
	if (last - first).days >= MAX_DAYS:
		frappe.throw(_("The period can be at most {0} days").format(MAX_DAYS))
	return first, last


def _minutes_of(value):
	if value in (None, ""):
		return None
	t = get_time(value)
	return t.hour * 60 + t.minute


def _windows(from_time, to_time, skip_lunch):
	"""Stretches of the day to look in, in minutes: the hours given, or else the working hours, less the lunch break."""
	settings = frappe.get_cached_doc("Japan Workplace Settings")
	start, end = _minutes_of(from_time), _minutes_of(to_time)
	given = start is not None or end is not None
	if start is None:
		start = _minutes_of(settings.work_start)
	if end is None:
		end = _minutes_of(settings.work_end)
	start = WORKING_HOURS[0] if start is None else start
	end = WORKING_HOURS[1] if end is None else end
	if end <= start:
		if given:
			frappe.throw(_("The end must be later than the start"))
		start, end = WORKING_HOURS
	lunch = _minutes_of(settings.lunch_start), _minutes_of(settings.lunch_end)
	if not skip_lunch or None in lunch or lunch[0] >= lunch[1]:
		return [(start, end)]
	cut = [(start, min(end, lunch[0])), (max(start, lunch[1]), end)]
	return [(a, b) for a, b in cut if a < b]


def _starts(dates, windows, minutes):
	"""Every half hour by the clock at which `minutes` fit."""
	for day in dates:
		for a, b in windows:
			m = -(-a // STEP) * STEP
			while m + minutes <= b:
				yield get_datetime(day) + _delta(m), get_datetime(day) + _delta(m + minutes)
				m += STEP


def _delta(minutes):
	from datetime import timedelta

	return timedelta(minutes=minutes)


def days_off(viewer, dates):
	"""Holidays of the viewer. Without a holiday list, Saturdays and Sundays: nothing says they are worked."""
	from japan_workplace.schedule.api import holiday_list_of, holidays_of

	if not holiday_list_of(viewer):
		return {d for d in dates if d.weekday() > 4}
	return {getdate(d) for d in holidays_of(viewer, dates)}


class _Facilities:
	"""Facilities of the kind wanted that the viewer may book, with the rules Facility Booking applies."""

	def __init__(self, facility_type, capacity, first, last):
		filters = {"disabled": 0}
		if facility_type:
			filters["facility_type"] = facility_type
		if cint(capacity):
			filters["capacity"] = (">=", cint(capacity))
		self.rows = frappe.get_list(
			"Facility",
			filters=filters,
			fields=[
				"name", "quantity", "available_from", "available_to", "max_booking_hours", "requires_approval", "approval_by_ringi",
			],
			order_by="capacity asc, name asc",
			limit_page_length=0,
		)  # fmt: skip
		self.bookings = {}
		for b in frappe.get_all(
			"Facility Booking",
			filters={
				"facility": ("in", [f.name for f in self.rows] or [""]),
				"docstatus": 1,
				"status": ("in", HOLDING_STATES),
				"from_datetime": ("<", add_days(last, 1)),
				"to_datetime": (">", first),
			},
			fields=["facility", "from_datetime", "to_datetime", "quantity"],
		):
			self.bookings.setdefault(b.facility, []).append(b)

	def free(self, start, end):
		return [
			{"name": f.name, "approval": bool(f.requires_approval or f.approval_by_ringi)}
			for f in self.rows
			if self._fits(f, start, end)
			and peak_quantity(self.bookings.get(f.name, ()), start, end) < max(cint(f.quantity), 1)
		]

	@staticmethod
	def _fits(f, start, end):
		if flt(f.max_booking_hours) and (end - start).total_seconds() / 3600 > flt(f.max_booking_hours):
			return False
		if f.available_from and start.time() < get_time(f.available_from):
			return False
		return not (f.available_to and (end.time() > get_time(f.available_to) or end.date() != start.date()))
