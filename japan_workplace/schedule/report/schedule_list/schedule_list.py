# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Schedule List (予定の一覧): what people are doing, as a list, with exactly what the group schedule page shows.
It is how the AI agent answers "where is Suzuki tomorrow?". Titles the viewer may not see never reach it."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate

from japan_workplace.schedule import api
from japan_workplace.schedule.names import as_answer, day_text, resolve_department, resolve_people, today_line
from japan_workplace.schedule.visibility import schedule_of, visible_people

MAX_DAYS = 14
MAX_ROWS = 200  # the AI agent cuts a report here without saying so


def execute(filters=None):
	api._check_role()
	try:
		return find(frappe._dict(filters or {}))
	except frappe.ValidationError as e:
		return as_answer(columns(), e)


def find(f):
	viewer = frappe.session.user
	first = getdate(f.from_date)
	last = getdate(f.to_date) if f.to_date else first
	if last < first:
		frappe.throw(_("The end must be later than the start"))
	if (last - first).days >= MAX_DAYS:
		frappe.throw(_("The period can be at most {0} days").format(MAX_DAYS))

	users = resolve_people(f.people)
	if not users and (f.department or f.schedule_group):
		department = resolve_department(f.department) if f.department else None
		users = api._chosen(department, 1 if f.include_sub is None else cint(f.include_sub), f.schedule_group, None)[0]
	chosen = visible_people(users or [viewer], viewer)
	shown = chosen[: api.PAGE_SIZE]
	entries, failed = schedule_of(shown, first, add_days(last, 1), viewer)
	people = api._people(shown)
	departments = {d["value"]: d["label"] for d in api.visible_departments()}

	order = {u: i for i, u in enumerate(shown)}
	entries.sort(key=lambda e: (order[e.person], e.start, e.end))
	data = [
		{
			"full_name": people[e.person].full_name,
			"department": departments.get(people[e.person].department),
			"start": e.start,
			"end": e.end,
			"schedule": e.label,
			"location": e.get("location"),
			"note": ", ".join(
				note
				for note, applies in (
					(_("All Day"), e.all_day),
					(_("Tentative"), e.tentative),
					(_("Free", context="Group Schedule"), not e.busy and e.kind == "event"),
				)
				if applies
			),
			"document_type": e.get("doctype"),
			"document": e.get("name"),
		}
		for e in entries
	]

	lines = [_("{0} people, {1} to {2}").format(len(shown), day_text(first), day_text(last)), today_line(last)]
	if failed:
		lines.insert(0, _("Could not read: {0}. Someone who looks free may be busy.").format(", ".join(_(x) for x in failed)))
	if len(chosen) > len(shown):
		lines.append(_("Only the first {0} of {1} people are listed.").format(len(shown), len(chosen)))
	if len(data) > MAX_ROWS:
		lines.append(_("Only the first {0} of {1} rows are listed. Choose fewer people or days.").format(MAX_ROWS, len(data)))
	elif free := [people[u].full_name for u in shown if u not in {e.person for e in entries}]:
		lines.append(_("Nothing scheduled: {0}").format(", ".join(free)))
	return columns(), data[:MAX_ROWS], "<br>".join(frappe.utils.escape_html(line) for line in lines)


def columns():
	return [
		{"fieldname": "full_name", "label": _("Name"), "fieldtype": "Data", "align": "left", "width": 130},
		{"fieldname": "department", "label": _("Department"), "fieldtype": "Data", "align": "left", "width": 130},
		{"fieldname": "start", "label": _("Starts"), "fieldtype": "Datetime", "width": 180},
		{"fieldname": "end", "label": _("Ends"), "fieldtype": "Datetime", "width": 180},
		{"fieldname": "schedule", "label": _("Schedule"), "fieldtype": "Data", "align": "left", "width": 230},
		{"fieldname": "location", "label": _("Location"), "fieldtype": "Data", "align": "left", "width": 140},
		{"fieldname": "note", "label": _("Note"), "fieldtype": "Data", "align": "left", "width": 110},
		{"fieldname": "document_type", "label": _("Type"), "fieldtype": "Data", "align": "left", "width": 110},
		{"fieldname": "document", "label": _("Document"), "fieldtype": "Dynamic Link", "options": "document_type", "width": 130},
	]
