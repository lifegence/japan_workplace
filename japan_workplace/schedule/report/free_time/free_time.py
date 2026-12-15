# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Free Time (空き時間): the search of the group schedule page as a report, which is how the AI agent reaches it.
People are given by user ID or by name."""

import frappe
from frappe import _
from frappe.utils import cint

from japan_workplace.schedule import api, free_time
from japan_workplace.schedule.names import as_answer, resolve_people, today_line

MAX_FACILITIES = 10


def execute(filters=None):
	api._check_role()
	try:
		return find(frappe._dict(filters or {}))
	except frappe.ValidationError as e:
		return as_answer(columns(), e)


def find(f):
	found = free_time.search(
		resolve_people(f.required),
		resolve_people(f.optional),
		cint(f.minutes) or 60,
		f.from_date,
		f.to_date,
		f.from_time,
		f.to_time,
		0 if f.include_lunch and cint(f.include_lunch) else 1,
		f.facility_type,
		f.capacity,
	)
	data = [
		{
			"start": s["start"],
			"end": s["end"],
			"busy": ", ".join(s["busy"]),
			"optional_busy": ", ".join(s["optional_busy"]),
			"half_day": ", ".join(s["half_day"]),
			"facilities": ", ".join(
				f"{r['name']} ({_('needs approval')})" if r["approval"] else r["name"] for r in s["facilities"][:MAX_FACILITIES]
			),
		}
		for s in found["slots"]
	]
	named = lambda people: ", ".join(f"{p['full_name']} ({p['user']})" for p in people)  # noqa: E731
	lines = [*found["warnings"], _("Required: {0}").format(named(found["required"]))]
	if found["optional"]:
		lines.append(_("Optional: {0}").format(named(found["optional"])))
	if found["almost"]:
		lines.insert(0, _("There is no time when everyone required is free. These are the times that only one of them cannot make."))
	elif not data:
		lines.insert(0, _("No free time was found. Try a longer period, other hours or a shorter length."))
	if found["more"]:
		lines.append(_("There are later times too. Start from a later date or hour to see them."))
	lines.append(today_line())
	return columns(), data, "<br>".join(frappe.utils.escape_html(line) for line in lines)


def columns():
	return [
		{"fieldname": "start", "label": _("Starts"), "fieldtype": "Datetime", "width": 180},
		{"fieldname": "end", "label": _("Ends"), "fieldtype": "Datetime", "width": 180},
		{"fieldname": "busy", "label": _("Required but Busy"), "fieldtype": "Data", "align": "left", "width": 180},
		{"fieldname": "optional_busy", "label": _("Optional and Busy"), "fieldtype": "Data", "align": "left", "width": 180},
		{"fieldname": "half_day", "label": _("Half Day Off"), "fieldtype": "Data", "align": "left", "width": 150},
		{"fieldname": "facilities", "label": _("Free Facilities"), "fieldtype": "Data", "align": "left", "width": 300},
	]
