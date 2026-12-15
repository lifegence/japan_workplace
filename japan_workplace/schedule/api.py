# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""What the group schedule page calls: whose schedules to show, the schedules themselves, and adding one."""

import json

import frappe
from frappe import _
from frappe.query_builder import CustomFunction
from frappe.utils import add_days, cint, get_datetime, get_time, getdate

from japan_workplace.org import concurrent_departments, members_of, user_departments_and_company
from japan_workplace.person_name import full_name
from japan_workplace.schedule.visibility import default_visibility, schedule_of, visible_people

Replace = CustomFunction("REPLACE", ["text", "old", "new"])
PAGE_SIZE = 50
MAX_PARTICIPANTS = 100
DEFAULT_HOURS = (8 * 60, 20 * 60)
DAY = 24 * 60


def _check_role():
	frappe.only_for(("Desk User", "System Manager"))


def _setting(name):
	return frappe.get_cached_doc("Japan Workplace Settings").get(name)


def _companies(viewer):
	"""Companies whose people the viewer may look at; None means every company."""
	if _setting("show_other_companies"):
		return None
	company = user_departments_and_company(viewer)[1]
	return [company] if company else []


def visible_departments():
	"""Departments of the viewer's company as a tree, parents first."""
	companies = _companies(frappe.session.user)
	filters = {"disabled": 0}
	if companies is not None:
		filters["company"] = ("in", companies or [""])
	departments, stack = [], []
	# Read without the Department permission, which ordinary employees do not have: only names, of their own company.
	for d in frappe.get_all("Department", filters=filters, fields=["name", "department_name", "lft", "rgt"], order_by="lft asc"):
		while stack and stack[-1] < d.rgt:
			stack.pop()
		departments.append({"value": d.name, "label": d.department_name or d.name, "depth": len(stack)})
		stack.append(d.rgt)
	return departments


def _posts():
	"""Departments of those who have a schedule: active employees with a user, also by a concurrent post."""
	employees = dict(
		frappe.get_all("Employee", filters={"status": "Active", "user_id": ("is", "set")}, fields=["name", "department"], as_list=True)
	)
	return {d for d in employees.values() if d} | {d for e, posts in concurrent_departments().items() if e in employees for d in posts}


def departments_with(people):
	"""The visible departments where someone is, or below which someone is. `people`: the departments that have someone.
	ERPNext makes a dozen departments with every company; those that no one is in only get in the way."""
	places = {d.name: d for d in frappe.get_all("Department", fields=["name", "lft", "rgt"])}
	used = [places[name].lft for name in people if name in places]
	return [d for d in visible_departments() if any(places[d["value"]].lft <= lft <= places[d["value"]].rgt for lft in used)]


@frappe.whitelist()
def get_options():
	"""Choices for "whose schedule": departments as a tree, groups, and the viewer's own department."""
	_check_role()
	viewer = frappe.session.user
	mine, _company = user_departments_and_company(viewer)
	return {
		"me": viewer,
		"my_name": full_name(viewer),
		"my_department": mine[0] if mine else None,
		"departments": departments_with(_posts()),
		"groups": frappe.get_list("Schedule Group", fields=["name", "group_name"], order_by="group_name asc", limit_page_length=0),
		"default_visibility": default_visibility(),
		"work_start": str(_setting("work_start") or "09:00:00"),
		"work_end": str(_setting("work_end") or "18:00:00"),
	}


@frappe.whitelist()
def search_people(txt: str | None = None):
	"""People the viewer may look at, by name, department or e-mail address, for the pickers."""
	_check_role()
	companies = _companies(frappe.session.user)
	e, d, u = frappe.qb.DocType("Employee"), frappe.qb.DocType("Department"), frappe.qb.DocType("User")
	q = (
		frappe.qb.from_(e)
		.join(u)
		.on(u.name == e.user_id)
		.left_join(d)
		.on(d.name == e.department)
		.select(e.user_id.as_("value"), e.employee_name.as_("label"), d.department_name.as_("description"))
		.where((e.status == "Active") & (u.enabled == 1))
		.orderby(e.employee_name)
		.limit(20)
	)
	if companies is not None:
		q = q.where(e.company.isin(companies or [""]))
	if txt := (txt or "").strip():
		like = "%" + txt.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
		# "鈴木花子" finds "鈴木 花子", with a space of either width.
		joined = Replace(Replace(e.employee_name, " ", ""), "\u3000", "")
		q = q.where(
			e.employee_name.like(like)
			| joined.like(like.replace(" ", "").replace("\u3000", ""))
			| d.department_name.like(like)
			| e.user_id.like(like)
		)
	return q.run(as_dict=True)


def _as_list(value):
	value = json.loads(value) if isinstance(value, str) and value else value
	if value and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
		frappe.throw(_("Invalid list of users"))
	return list(dict.fromkeys(value or []))


def _chosen(department, include_sub, group, users):
	"""Users asked for, in the order to show them, and who is there by a concurrent post."""
	if users := _as_list(users):
		return users, {}
	if group:
		doc = frappe.get_doc("Schedule Group", group)
		doc.check_permission("read")
		return [m.user for m in doc.members], {}
	if department:
		members = members_of(department, cint(include_sub))
		return _sorted([m.user for m in members]), {m.user: m.department for m in members if m.concurrent}
	filters = {"status": "Active", "user_id": ("is", "set")}
	companies = _companies(frappe.session.user)
	if companies is not None:
		filters["company"] = ("in", companies or [""])
	return _sorted([*frappe.get_all("Employee", filters=filters, pluck="user_id"), frappe.session.user]), {}


def _sorted(users):
	"""The viewer first, then by department and name."""
	people = _people(users)
	order = dict(frappe.get_all("Department", fields=["name", "lft"], as_list=True))
	key = lambda u: (u != frappe.session.user, order.get(people[u].department) or 0, people[u].full_name or "", u)  # noqa: E731
	return sorted(dict.fromkeys(users), key=key)


def _people(users):
	found = {u: frappe._dict(user=u, full_name=None, department=None) for u in users}
	if not found:
		return found  # an empty list would match the employees without a user
	for e in frappe.get_all(
		"Employee",
		filters={"user_id": ("in", users or [""]), "status": "Active"},
		fields=["user_id", "employee_name", "department"],
	):
		found[e.user_id].update(full_name=e.employee_name, department=e.department)
	for p in found.values():
		p.full_name = p.full_name or full_name(p.user)
	return found


@frappe.whitelist()
def get_schedule(
	start: str,
	days: int = 1,
	department: str | None = None,
	include_sub: int = 1,
	group: str | None = None,
	users: str | list | None = None,
	page: int = 1,
):
	"""Schedules of up to 50 people for one day or seven. Times are minutes from midnight, cut at each day."""
	_check_role()
	viewer = frappe.session.user
	first = getdate(start)
	days = 7 if cint(days) > 1 else 1
	chosen, concurrent = _chosen(department, include_sub, group, users)
	chosen = visible_people(chosen, viewer)
	pages = max(-(-len(chosen) // PAGE_SIZE), 1)
	page = min(max(cint(page), 1), pages)
	shown = chosen[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
	entries, failed = schedule_of(shown, first, add_days(first, days), viewer)

	info = _people(shown)
	names = {d: frappe.get_cached_value("Department", d, "department_name") or d for d in {p.department for p in info.values()} | set(concurrent.values()) if d}
	dates = [getdate(add_days(first, i)) for i in range(days)]
	cells = [c for e in entries for c in _by_day(e, dates)]
	start_min, end_min = _hours(cells)
	return {
		"dates": [str(d) for d in dates],
		"holidays": holidays_of(viewer, dates),
		"start": start_min,
		"end": end_min,
		"people": [
			{
				"user": u,
				"full_name": info[u].full_name,
				"department": names.get(concurrent.get(u) or info[u].department),
				"concurrent": u in concurrent,
				"me": u == viewer,
			}
			for u in shown
		],
		"entries": cells,
		"failed": [_(f) for f in failed],
		"total": len(chosen),
		"page": page,
		"pages": pages,
	}


def _by_day(e, dates):
	"""One copy of the entry for each day it touches, with the times inside that day."""
	for d in dates:
		midnight = get_datetime(d)
		begins = max((e.start - midnight).total_seconds() // 60, 0)
		ends = min((e.end - midnight).total_seconds() // 60, DAY)
		if begins < ends:
			yield {
				**{k: v for k, v in e.items() if k not in ("start", "end")},
				"date": str(d),
				"start": int(begins),
				"end": int(ends),
			}


def _hours(cells):
	"""The hours to draw: 8 to 20, wider when the working hours or an entry are outside."""
	start, end = DEFAULT_HOURS
	for name, limit in (("work_start", min), ("work_end", max)):
		if value := _setting(name):
			t = get_time(value)
			minutes = t.hour * 60 + t.minute
			start, end = (limit(start, minutes), end) if limit is min else (start, limit(end, minutes))
	for c in cells:
		if not c["all_day"]:
			start, end = min(start, c["start"]), max(end, c["end"])
	return start // 60 * 60, -(-end // 60) * 60


def holiday_list_of(user):
	from erpnext.setup.doctype.employee.employee import get_holiday_list_for_employee

	employee = frappe.db.get_value("Employee", {"user_id": user, "status": "Active"})
	return get_holiday_list_for_employee(employee, raise_exception=False) if employee else None


def holidays_of(viewer, dates):
	holiday_list = holiday_list_of(viewer)
	if not holiday_list:
		return {}
	return {
		str(h.holiday_date): frappe.utils.strip_html(h.description or "")
		for h in frappe.get_all(
			"Holiday",
			filters={"parent": holiday_list, "parenttype": "Holiday List", "holiday_date": ("in", dates)},
			fields=["holiday_date", "description"],
		)
	}


@frappe.whitelist(methods=["POST"])
def create_schedule(
	subject: str,
	start: str,
	end: str,
	all_day: int = 0,
	participants: str | list | None = None,
	visibility: str | None = None,
	show_as_free: int = 0,
	facility: str | None = None,
	location: str | None = None,
	description: str | None = None,
):
	"""Add a schedule for the user and the participants.

	With a facility this makes a Facility Booking, and the booking makes the Event: making both here would put the
	same meeting in the schedule twice. Everything is one transaction: if the facility is taken, nothing is made.
	"""
	_check_role()
	me = frappe.session.user
	if not (subject or "").strip():
		frappe.throw(_("Enter a subject"))
	people = [u for u in _as_list(participants) if u != me]
	if len(people) > MAX_PARTICIPANTS:
		frappe.throw(_("At most {0} participants").format(MAX_PARTICIPANTS))
	if refused := set(people) - set(visible_people(people, me)):
		frappe.throw(_("You cannot add these people: {0}").format(", ".join(sorted(refused))), frappe.PermissionError)
	starts, ends = get_datetime(start), get_datetime(end)
	if cint(all_day):
		starts, ends = get_datetime(getdate(start)), get_datetime(getdate(end))
	if not starts or not ends or ends < starts or (ends == starts and not cint(all_day)):
		frappe.throw(_("The end must be later than the start"))

	if facility:
		if cint(all_day):
			frappe.throw(_("Choose the times to book a facility"))
		doc = frappe.get_doc(
			{
				"doctype": "Facility Booking", "facility": facility, "title": subject.strip(), "from_datetime": starts,
				"to_datetime": ends, "attendees": [{"user": u} for u in people], "notes": description,
				"visibility": visibility, "show_as_free": cint(show_as_free), "notify_attendees": 1,
			}
		).insert()  # fmt: skip
		doc.submit()
	else:
		doc = frappe.get_doc(
			{
				"doctype": "Event", "subject": subject.strip(), "event_category": "Meeting" if people else "Event",
				"event_type": "Private", "starts_on": starts, "ends_on": ends, "all_day": cint(all_day),
				"location": location, "description": frappe.utils.escape_html(description or "").replace("\n", "<br>"),
				"jw_visibility": visibility, "jw_show_as_free": cint(show_as_free),
				"jw_notify_participants": 1,
				"event_participants": [{"reference_doctype": "User", "reference_docname": u, "email": u} for u in people],
			}
		).insert()  # fmt: skip
	return {"doctype": doc.doctype, "name": doc.name, "status": doc.status}


@frappe.whitelist()
def find_time(
	required: str | list | None = None,
	optional: str | list | None = None,
	minutes: int = 60,
	from_date: str | None = None,
	to_date: str | None = None,
	from_time: str | None = None,
	to_time: str | None = None,
	skip_lunch: int = 1,
	facility_type: str | None = None,
	capacity: int = 0,
	after: str | None = None,
):
	"""Times when the people, and a facility if a type or a capacity is given, are free. See `free_time.search`."""
	from japan_workplace.schedule import free_time

	_check_role()
	return free_time.search(
		_as_list(required), _as_list(optional), minutes, from_date, to_date, from_time, to_time, skip_lunch,
		facility_type, capacity, after,
	)  # fmt: skip
