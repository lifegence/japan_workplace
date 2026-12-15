# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""The personal page (個人ページ): today, what waits for me, and the news, on one screen.

The page first asks for its layout and then for each part by itself, so that one part that is slow or broken does not
hold back the others. Every part is about the person who is logged in: there is no argument to see someone else's.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_datetime, get_last_day_of_week, getdate, nowdate, strip_html

from japan_workplace.bulletin import board
from japan_workplace.bulletin.audience import is_addressed
from japan_workplace.org import members_of, user_departments_and_company
from japan_workplace.person_name import full_name
from japan_workplace.ringi.report.my_approval_tasks.my_approval_tasks import my_requests, waiting_tasks
from japan_workplace.schedule.api import _check_role, _people
from japan_workplace.schedule.visibility import schedule_of
from japan_workplace.workplace_portal.layout import ASSIGNED, LIST, filters_of
from japan_workplace.workplace_portal.personal import is_allowed, page_of

MAX_ROWS = 20
MAX_COUNT = 100  # a list counts no further
WHEREABOUTS = ("Leave", "Attendance Requests", "Whereabouts")  # sources of the group schedule
# Used while no layout is made for a person. Figures are only in layouts: which number matters differs by company.
STANDARD = (
	("Today's Schedule", "Left"),
	("Waiting for Me", "Left"),
	("Phone Messages", "Left"),
	("My ToDo", "Left"),
	("Announcements", "Center"),
	("My Requests", "Center"),
	("Quick Actions", "Right"),
	("Department Today", "Right"),
	("Links", "Right"),
)
# label, page or DocType, opens a new document, icon
ACTIONS = (
	("Group Schedule", "group-schedule", False, "calendar"),
	("Book a Facility", "facility-availability", False, "map-pin"),
	("New Ringi", "Ringi", True, "file-text"),
	("New Post", "Bulletin Post", True, "message-square"),
	("Employee Directory", "employee-directory", False, "users"),
	("Expense Claim", "Expense Claim", True, "receipt"),
	("Leave Application", "Leave Application", True, "sun"),
)


# The layout --------------------------------------------------------------------


def layout_of(user):
	"""The person's own layout. Else, of those made for them, the one with the highest priority; None when there is none."""
	if own := page_of(user):
		return own
	for name in frappe.get_all("Workplace Home Layout", filters={"disabled": 0}, order_by="priority desc, name asc", pluck="name"):
		doc = frappe.get_cached_doc("Workplace Home Layout", name)
		rows = [frappe._dict(audience_type=t.target_type, audience=t.target, include_sub=t.include_sub) for t in doc.targets]
		if not rows or is_addressed(frappe._dict(audience_scope="Chosen", audience=rows), user):
			return doc
	return None


@frappe.whitelist()
def get_layout(user: str | None = None):
	"""The parts the person gets. A System Manager may ask for another person, to check a layout: this says which parts,
	links and cards they get, not what is in them."""
	_check_role()
	me = frappe.session.user
	if user and user != me:
		frappe.only_for("System Manager")
		if not frappe.db.get_value("User", {"name": user, "enabled": 1}):
			frappe.throw(_("{0} is not an active user").format(user))
	user = user or me
	doc = layout_of(user)
	rows = doc.parts if doc else [frappe._dict(part=part, column=column) for part, column in STANDARD]
	links = _links(doc.links if doc else [], user)
	contents = {
		"Links": links["Links"],
		"Quick Actions": links["Quick Actions"] or _standard_actions(user),
		"Figures": _cards(doc.cards if doc else [], user),
	}
	parts = []
	for r in rows:
		if r.part in contents and not contents[r.part]:
			continue  # no empty box for links that are not set or figures the person may not see
		if not _is_available(r.part) or (r.part == LIST and not _may(r.document_type, user)):
			continue
		part = {
			"part": r.part,
			"title": r.title or _title(r),
			"column": r.column,
			"rows": min(max(cint(r.rows) or 5, 1), MAX_ROWS),
			"items": contents.get(r.part),
		}
		if r.part == "Today's Schedule":
			part["period"] = r.period or ""
		if r.part == LIST:
			part.update(row=r.name, document_type=r.document_type)
		parts.append(part)
	own = bool(doc and doc.doctype == "Workplace Personal Page")
	return {
		"layout": doc.name if doc and not own else None,
		"own": own,
		"can_change": is_allowed(),
		"parts": parts,
		"name": full_name(user),
		"today": nowdate(),
	}


def _title(row):
	if row.part == LIST:
		return _(row.document_type)
	if row.part == "Today's Schedule" and row.period in ("This Week", "Next 7 Days"):
		return _("Schedule: {0}").format(_(row.period))
	return _(row.part, context="Workplace Home Part")


def _is_available(part):
	return True  # Department Today shows whereabouts set by people themselves even without HRMS


def _may(doctype, user, ptype="read"):
	return bool(frappe.db.exists("DocType", doctype)) and bool(frappe.has_permission(doctype, ptype, user=user))


def _visible_links(rows, user):
	return [r for r in rows if not r.document_type or _may(r.document_type, user, "create" if r.new_document else "read")]


def _links(rows, user):
	found = {"Links": [], "Quick Actions": []}
	for r in _visible_links(rows, user):
		found[r.shown_in].append(
			{"label": r.label, "url": r.url, "doctype": r.document_type, "new": bool(r.new_document), "icon": r.icon}
		)
	return found


def _standard_actions(user):
	found = []
	for label, target, new, icon in ACTIONS:
		is_page = target == target.lower()
		if is_page or _may(target, user, "create" if new else "read"):
			found.append({"label": _(label), "url": f"/desk/{target}" if is_page else None, "doctype": None if is_page else target, "new": new, "icon": icon})
	return found


def _cards(rows, user):
	"""Number cards whose data the person may read. The number itself is worked out by Frappe, with their permissions."""
	found = []
	for r in rows:
		if not frappe.db.exists("Number Card", r.number_card):
			continue
		card = frappe.get_cached_doc("Number Card", r.number_card)
		# System Managers pass the check of the card whatever it shows, so its data is asked for as well.
		if card.document_type and not _may(card.document_type, user):
			continue
		if frappe.has_permission("Number Card", "read", doc=card, user=user):
			found.append({"name": card.name, "label": _(card.label)})
	return found


# The parts ---------------------------------------------------------------------


@frappe.whitelist()
def get_part(part: str, rows: int = 5, row: str | None = None, period: str | None = None):
	"""Contents of one part: {rows, total, ...}. A part that cannot be read says so and leaves an entry in the Error Log.

	`row` is for a list: which one of the person's layout. What it lists is read from there, not from the request."""
	_check_role()
	if part != LIST and part not in PARTS:
		frappe.throw(_("Unknown part"))
	limit = min(max(cint(rows), 1), MAX_ROWS)
	try:
		if part == LIST:
			return listed(frappe.session.user, limit, row)
		if part == "Today's Schedule":
			return todays_schedule(frappe.session.user, limit, period)
		return PARTS[part](frappe.session.user, limit)
	except Exception:
		frappe.clear_messages()
		frappe.log_error(title=f"Home page: could not read {part}")
		return {"failed": True, "rows": [], "total": 0}


def _cut(rows, limit, **kw):
	return {"rows": rows[:limit], "total": len(rows), **kw}


def todays_schedule(user, limit, period=None):
	"""Everything of today, or of the days to come: a meeting must not be missing because there are many."""
	today = getdate()
	last = {"This Week": getdate(get_last_day_of_week(today)), "Next 7 Days": add_days(today, 6)}.get(period, today)
	entries, failed = schedule_of([user], nowdate(), add_days(last, 1), user)
	entries.sort(key=lambda e: (not e.all_day, e.start, e.end))
	rows = []
	for n in range((last - today).days + 1):
		day = add_days(today, n)
		# What goes on over several days is there on each of them.
		rows += [
			{"day": day, **{k: e.get(k) for k in ("start", "end", "all_day", "tentative", "kind", "label", "location", "doctype", "name")}}
			for e in entries
			if get_datetime(e.start) < get_datetime(add_days(day, 1)) and get_datetime(e.end) > get_datetime(day)
		]
	return {"rows": rows, "total": len(rows), "unread_sources": [_(f) for f in failed]}


def listed(user, limit, row):
	"""The documents of a list, read with the permissions of the person."""
	doc = layout_of(user)
	r = next((p for p in doc.parts if p.name == row and p.part == LIST), None) if doc else None
	if not r:
		return {"failed": True, "rows": [], "total": 0}  # the layout was changed in another window
	meta = frappe.get_meta(r.document_type)
	title = meta.get_title_field()
	by = r.sort_by or "modified"
	by_date = by in ("creation", "modified") or meta.get_field(by).fieldtype in ("Date", "Datetime")
	fields = {"name", title, by} | ({"status"} if meta.has_field("status") else set())
	filters = filters_of(r)
	if r.only_mine == ASSIGNED:
		filters.append([r.document_type, ASSIGNED, "like", f'%"{user}"%'])
	elif r.only_mine:
		filters.append([r.document_type, r.only_mine, "=", user])
	found = frappe.get_list(
		r.document_type,
		filters=filters,
		fields=sorted(fields),
		order_by=f"`tab{r.document_type}`.`{by}` {'desc' if r.sort_descending or not r.sort_by else 'asc'}",
		limit=MAX_COUNT,
		distinct=True,
	)
	rows = [
		{
			"name": d.name,
			"title": " ".join(strip_html(str(d.get(title) or "")).split())[:120] or d.name,
			"status": _(d.status, context=r.document_type) if d.get("status") else None,
			"date": str(d.get(by))[:10] if by_date and d.get(by) else None,
		}
		for d in found
	]
	return _cut(rows, limit, more=len(rows) == MAX_COUNT, date_label=_(meta.get_label(by)))


def waiting_for_me(user, limit):
	return _cut([_task(t) for t in waiting_tasks(user)], limit)


def requests(user, limit):
	return _cut([_task(t) for t in my_requests(user)], limit)


def _task(t):
	return {k: t[k] for k in ("task", "document_type", "document", "title", "current_step", "requested_by", "date")}


def announcements(user, limit):
	return {"rows": board.for_home(user, limit), "total": board.unread_count(user)}


def department_today(user, limit):
	"""Colleagues of the person's departments who are off, at home or out today."""
	departments, _company = user_departments_and_company(user)
	users = list(dict.fromkeys(m.user for d in departments for m in members_of(d) if m.user != user))
	entries, failed = schedule_of(users, nowdate(), add_days(getdate(), 1), user, only=WHEREABOUTS)
	people = _people(list({e.person for e in entries}))
	rows = list({(e.person, e.label): {"full_name": people[e.person].full_name, "label": e.label} for e in entries}.values())
	rows.sort(key=lambda r: (r["label"], r["full_name"]))
	return _cut(rows, limit, unread_sources=[_(f) for f in failed], no_department=not departments)


def my_todo(user, limit):
	"""Open ToDos by due date. What already stands under Waiting for Me is left out."""
	shown = {(t["document_type"], t["document"]) for t in waiting_tasks(user)}
	todos = [
		t
		for t in frappe.get_all(
			"ToDo",
			filters={"allocated_to": user, "status": "Open"},
			fields=["name", "description", "date", "priority", "reference_type", "reference_name"],
			order_by="creation desc",
		)
		if (t.reference_type, t.reference_name) not in shown
	]
	todos.sort(key=lambda t: (t.date is None, t.date or getdate()))
	return _cut(
		[{"name": t.name, "text": " ".join(strip_html(t.description or "").split())[:120], "date": t.date, "late": bool(t.date and t.date < getdate())} for t in todos],
		limit,
	)


def phone_messages(user, limit):
	"""Phone messages for the person that are not done yet, the newest first."""
	rows = frappe.get_all(
		"Phone Message",
		filters={"for_user": user, "status": ("!=", "Done")},
		fields=["name", "title", "request", "received_at", "status", "taken_by_name", "phone"],
		order_by="received_at desc",
	)
	return _cut(
		[{**r, "request": _(r.request), "unread": r.status == "Unread"} for r in rows],
		limit,
		unread=sum(r.status == "Unread" for r in rows),
	)


PARTS = {
	"Phone Messages": phone_messages,
	"Today's Schedule": todays_schedule,
	"Waiting for Me": waiting_for_me,
	"Announcements": announcements,
	"Department Today": department_today,
	"My ToDo": my_todo,
	"My Requests": requests,
}
