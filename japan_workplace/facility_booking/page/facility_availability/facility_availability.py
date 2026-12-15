# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Facility availability: facilities x time slots for one day (the usual Japanese facility booking screen)."""

import datetime

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, get_time, getdate

from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import HOLDING_STATES
from japan_workplace.person_name import full_name

DEFAULT_START = datetime.time(8, 0)
DEFAULT_END = datetime.time(20, 0)
SLOT_MINUTES = 30


def _minutes(t: datetime.time) -> int:
	return t.hour * 60 + t.minute


@frappe.whitelist()
def get_availability(
	date: str,
	facility_type: str | None = None,
	company: str | None = None,
	location: str | None = None,
	facility: str | None = None,
):
	"""Facilities and their holding bookings on `date`, with times as minutes from midnight (clipped to the day).

	Only facilities and bookings the user can read are returned (Desk users can read all bookings by design).
	"""
	day = getdate(date)
	day_start = get_datetime(day)
	day_end = get_datetime(add_days(day, 1))

	filters = {"disabled": 0}
	if facility:
		filters["name"] = facility
	if facility_type:
		filters["facility_type"] = facility_type
	if company:
		filters["company"] = company
	if location:
		filters["location"] = ("like", f"%{location}%")
	facilities = frappe.get_list(
		"Facility",
		filters=filters,
		fields=[
			"name",
			"facility_type",
			"location",
			"capacity",
			"requires_approval",
			"approval_by_ringi",
			"quantity",
			"available_from",
			"available_to",
		],
		order_by="facility_type asc, name asc",
		limit_page_length=0,
	)

	start = min([_minutes(get_time(f.available_from)) for f in facilities if f.available_from] + [_minutes(DEFAULT_START)])
	end = max([_minutes(get_time(f.available_to)) for f in facilities if f.available_to] + [_minutes(DEFAULT_END)])
	for f in facilities:
		f.quantity = max(cint(f.quantity), 1)
		f.open_from = _minutes(get_time(f.available_from)) if f.available_from else 0
		f.open_to = _minutes(get_time(f.available_to)) if f.available_to else 24 * 60
		for key in ("available_from", "available_to"):
			f[key] = get_time(f[key]).strftime("%H:%M") if f[key] else None

	bookings = []
	if facilities:
		rows = frappe.get_list(
			"Facility Booking",
			filters={
				"facility": ("in", [f.name for f in facilities]),
				"docstatus": 1,
				"status": ("in", HOLDING_STATES),
				"from_datetime": ("<", day_end),
				"to_datetime": (">", day_start),
			},
			fields=["name", "facility", "title", "from_datetime", "to_datetime", "status", "booked_by", "quantity"],
			order_by="from_datetime asc",
			limit_page_length=0,
		)
		user = frappe.session.user
		for b in rows:
			s = max(get_datetime(b.from_datetime), day_start)
			e = min(get_datetime(b.to_datetime), day_end)
			bookings.append(
				{
					"name": b.name,
					"facility": b.facility,
					"title": b.title,
					"status": b.status,
					"booked_by": b.booked_by,
					"booked_by_name": full_name(b.booked_by),
					"is_mine": b.booked_by == user,
					"quantity": max(cint(b.quantity), 1),
					"start": int((s - day_start).total_seconds() // 60),
					"end": int((e - day_start).total_seconds() // 60),
					"from_datetime": str(b.from_datetime),
					"to_datetime": str(b.to_datetime),
				}
			)
			# Bookings outside the default hours widen the grid so nothing is hidden.
			start = min(start, bookings[-1]["start"])
			end = max(end, bookings[-1]["end"])

	start = start // 60 * 60
	end = min(24 * 60, -(-end // 60) * 60)
	return {
		"date": str(day),
		"slot_minutes": SLOT_MINUTES,
		"start": start,
		"end": end,
		"facilities": facilities,
		"bookings": bookings,
	}


@frappe.whitelist()
def get_week(facility: str, start_date: str):
	"""One facility for seven days from start_date: the same data as get_availability, one entry per day."""
	if not frappe.has_permission("Facility", "read", facility):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	days = [get_availability(str(add_days(getdate(start_date), i)), facility=facility) for i in range(7)]
	if not days[0]["facilities"]:
		frappe.throw(_("Facility {0} is disabled or not found").format(facility))
	return {
		"facility": days[0]["facilities"][0],
		"slot_minutes": SLOT_MINUTES,
		"start": min(d["start"] for d in days),
		"end": max(d["end"] for d in days),
		"days": [{"date": d["date"], "bookings": d["bookings"]} for d in days],
	}
