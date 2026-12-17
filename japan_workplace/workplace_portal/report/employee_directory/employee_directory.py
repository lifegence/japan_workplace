# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Employee Directory (社員名簿) as a report. It is how the AI agent answers "what is Suzuki's extension?" and "who is in
General Affairs?", with the fields the page shows and no others."""

import frappe
from frappe import _
from frappe.utils import cint

from japan_workplace.schedule.api import _check_role
from japan_workplace.schedule.names import as_answer, resolve_department
from japan_workplace.workplace_portal.directory import search, sees_superior

MAX_ROWS = 200  # the AI agent cuts a report here without saying so


def execute(filters=None):
	_check_role()
	f = frappe._dict(filters or {})
	try:
		department = resolve_department(f.department) if f.department else None
	except frappe.ValidationError as e:
		return as_answer(columns(), e)
	found, departments = search(f.search, department, 1 if f.include_sub is None else cint(f.include_sub))
	label = lambda d: departments[d].department_name if d in departments else d  # noqa: E731
	names = {e.name: e.employee_name for e, _posts in search()[0]}
	data = [
		{
			"full_name": e.employee_name,
			"kana": e.kana,
			"department": label(e.department),
			"concurrent": ", ".join(label(d) for d in posts),
			"designation": e.designation,
			"branch": e.branch,
			"superior": names.get(e.reports_to) if sees_superior(e) else None,
			"extension": e.jw_extension,
			"work_mobile": e.jw_work_mobile,
			"email": e.company_email,
		}
		for e, posts in found[:MAX_ROWS]
	]
	message = _("{0} people").format(len(found))
	if len(found) > MAX_ROWS:
		message = _("Only the first {0} of {1} people are listed.").format(MAX_ROWS, len(found))
	return columns(), data, message


def columns():
	fields = (
		("full_name", _("Name"), 130), ("kana", _("Kana"), 140), ("department", _("Department"), 140),
		("concurrent", _("Concurrent Posts"), 140), ("designation", _("Designation"), 110), ("branch", _("Branch"), 100),
		("superior", _("Superior"), 120), ("extension", _("Extension Number"), 90), ("work_mobile", _("Work Mobile"), 130),
		("email", _("Company Email"), 200),
	)  # fmt: skip
	return [{"fieldname": n, "label": label, "fieldtype": "Data", "align": "left", "width": w} for n, label, w in fields]
