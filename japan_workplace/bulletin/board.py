# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""What the bulletin board page calls: the list, one post (which marks it as read), who has read it, and the choices for
the audience. The board shows a manager the same as anyone else, what is addressed to them; the list view shows all."""

import json

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime

from japan_workplace.bulletin import delivery
from japan_workplace.bulletin.audience import (
	EVERYONE_ROLES,
	addressed_condition,
	current_condition,
	is_addressed,
	is_current,
	is_released,
	members,
	released_condition,
)
from japan_workplace.bulletin.doctype.bulletin_category.bulletin_category import is_manager
from japan_workplace.org import user_departments_and_company
from japan_workplace.schedule.api import _companies, visible_departments

PAGE_SIZE = 30
SNIPPET = 80


def _check_role():
	frappe.only_for(("Desk User", "System Manager"))


def _unread(user):
	"""Not yet read by the user, who is not its sender."""
	u = frappe.db.escape(user)
	return f"""(`tabBulletin Post`.sender != {u} and not exists (select 1 from `tabBulletin Read Log` r
		where r.post = `tabBulletin Post`.name and r.user = {u} and r.first_read_on is not null))"""


def unread_count(user=None):
	user = user or frappe.session.user
	return frappe.db.sql(
		f"select count(*) from `tabBulletin Post` where {current_condition()} and {addressed_condition(user)} and {_unread(user)}"
	)[0][0]


def for_home(user, limit):
	"""What is on the board for the user: important posts first, then unread ones, then the newest."""
	return frappe.db.sql(
		f"""select name, title, category, important, publish_on, {_unread(user)} as unread from `tabBulletin Post`
		where {current_condition()} and {addressed_condition(user)}
		order by important desc, unread desc, publish_on desc, name desc limit %(limit)s""",
		{"limit": cint(limit)},
		as_dict=True,
	)


@frappe.whitelist()
def get_board(
	category: str | None = None, search: str | None = None, past: int = 0, unread_only: int = 0, start: int = 0, limit: int = PAGE_SIZE
):
	"""Posts for the viewer and those they sent: pinned ones first, then the newest."""
	_check_role()
	user = frappe.session.user
	mine = f"`tabBulletin Post`.sender = {frappe.db.escape(user)}"
	readable = f"({mine} or {addressed_condition(user)})"
	current, released, unread = current_condition(), released_condition(), _unread(user)
	period = f"({released} and not {current})" if cint(past) else current
	where, values = [period, readable], {}
	if category:
		where.append("`tabBulletin Post`.category = %(category)s")
		values["category"] = category
	if cint(unread_only):
		where.append(unread)
	for i, word in enumerate((search or "").replace("　", " ").split()[:5]):
		where.append(f"`tabBulletin Post`.search_text like %(word{i})s")
		values[f"word{i}"] = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
	limit = min(max(cint(limit), 1), 100)
	values.update(start=max(cint(start), 0), limit=limit + 1, today=frappe.utils.today())
	# Only a post that is still on the board is kept at the top.
	order = "publish_on desc" if cint(past) else "pinned desc, publish_on desc"
	rows = frappe.db.sql(
		f"""select name, title, category, important, sender, sender_name, sender_department, publish_on, expires_on, search_text,
			(pinned_until is not null and pinned_until >= %(today)s) as pinned, {unread} as unread
		from `tabBulletin Post` where {" and ".join(where)} order by {order}, name desc limit %(limit)s offset %(start)s""",
		values,
		as_dict=True,
	)
	departments = _department_names({r.sender_department for r in rows})
	for r in rows:
		text = " ".join(r.pop("search_text")[len(r.title) :].split())
		r.snippet = text[:SNIPPET] + ("…" if len(text) > SNIPPET else "")
		r.pinned = cint(r.pinned) if not cint(past) else 0
		r.sender_department = departments.get(r.sender_department)
		r.mine = r.sender == user
	return {
		"posts": rows[:limit],
		"more": len(rows) > limit,
		"categories": _categories(readable, current, unread),
		"waiting": _waiting(user),
	}


def _department_names(names):
	return dict(
		frappe.get_all("Department", filters={"name": ("in", list(names - {None}) or [""])}, fields=["name", "department_name"], as_list=True)
	)


def _categories(readable, current, unread):
	counts = {
		r.category: r
		for r in frappe.db.sql(
			f"""select category, count(*) as posts, sum({unread}) as unread from `tabBulletin Post`
			where {current} and {readable} group by category""",
			as_dict=True,
		)
	}
	return [
		{"name": c.name, "description": c.description, "posts": cint(counts[c.name].posts) if c.name in counts else 0, "unread": cint(counts[c.name].unread) if c.name in counts else 0}
		for c in frappe.get_all("Bulletin Category", fields=["name", "description", "disabled"], order_by="sequence asc, name asc")
		if not c.disabled or c.name in counts
	]


def _waiting(user):
	"""The viewer's own posts that are not out yet, with their state."""
	return frappe.get_all(
		"Bulletin Post",
		filters={"sender": user, "status": ("in", ("Draft", "Pending Approval", "Scheduled"))},
		fields=["name", "title", "status", "publish_on", "return_reason"],
		order_by="modified desc",
		limit=20,
	)


@frappe.whitelist(methods=["POST"])
def open_post(name: str):
	"""The post with its attachments and comments. Opening it is what counts as having read it."""
	_check_role()
	doc = frappe.get_doc("Bulletin Post", name)
	doc.check_permission("read")
	user = frappe.session.user
	if user != doc.sender and is_released(doc) and is_addressed(doc, user):
		delivery.record(doc.name, [user], "first_read_on", now_datetime())
	manage = user == doc.sender or is_manager(user)
	comments = frappe.get_all(
		"Comment",
		filters={"reference_doctype": doc.doctype, "reference_name": doc.name, "comment_type": "Comment"},
		fields=["name", "content", "comment_by", "comment_email", "creation"],
		order_by="creation asc",
	)
	return {
		"name": doc.name,
		"title": doc.title,
		"category": doc.category,
		"content": doc.content,
		"important": doc.important,
		"status": doc.status,
		"current": is_current(doc),
		"released": is_released(doc),
		"sender_name": doc.sender_name,
		"sender_department": _department_names({doc.sender_department}).get(doc.sender_department),
		"publish_on": doc.publish_on,
		"expires_on": doc.expires_on,
		"audience": _audience_text(doc),
		"attachments": _attachments(doc, comments),
		"allow_comments": bool(doc.allow_comments) and is_released(doc),
		"comments": comments,
		"can_manage": manage,
		"can_approve": doc.can_approve(user),
		"readers": _reader_counts(doc) if manage and is_released(doc) else None,
	}


def _attachments(doc, comments):
	"""Files attached to the post, without the pictures shown in its text and in the comments."""
	shown = (doc.content or "") + "".join(c.content or "" for c in comments)
	files = frappe.get_all(
		"File",
		filters={"attached_to_doctype": doc.doctype, "attached_to_name": doc.name},
		fields=["name", "file_name", "file_url", "file_size"],
		order_by="creation asc",
	)
	return [f for f in files if f.file_url not in shown]


def _audience_text(doc):
	if doc.audience_scope == "Everyone":
		return _("Everyone")
	return ", ".join(r.label or r.audience for r in doc.audience)


def _read_on(doc):
	return dict(
		frappe.get_all("Bulletin Read Log", filters={"post": doc.name, "first_read_on": ("is", "set")}, fields=["user", "first_read_on"], as_list=True)
	)


def _reader_counts(doc):
	people = members(doc.audience_scope, doc.audience, doc.sender)
	return {"read": len(people & set(_read_on(doc))), "total": len(people)}


@frappe.whitelist()
def get_readers(name: str):
	"""Who has read it and who has not, by department. For its sender and the managers. People of companies the viewer may
	not look at are only counted."""
	doc = frappe.get_doc("Bulletin Post", name)
	if frappe.session.user != doc.sender and not is_manager():
		frappe.throw(_("Only the sender can do this"), frappe.PermissionError)
	people, read_on = members(doc.audience_scope, doc.audience, doc.sender), _read_on(doc)
	employees = {
		e.user_id: e
		for e in frappe.get_all(
			"Employee", filters={"status": "Active", "user_id": ("in", list(people) or [""])}, fields=["user_id", "employee_name", "department", "company"]
		)
	}
	names = dict(frappe.get_all("User", filters={"name": ("in", list(people) or [""])}, fields=["name", "full_name"], as_list=True))
	departments = _department_names({e.department for e in employees.values()})
	companies = None if is_manager() else _companies(frappe.session.user)
	groups, hidden = {}, {"read": 0, "unread": 0}
	for user in people:
		e = employees.get(user)
		if companies is not None and e and e.company not in companies:
			hidden["read" if user in read_on else "unread"] += 1
			continue
		label = (departments.get(e.department) if e else None) or _("No department")
		group = groups.setdefault(label, {"department": label, "read": [], "unread": []})
		row = {"name": (e.employee_name if e else None) or names.get(user) or user}
		if user in read_on:
			group["read"].append({**row, "on": read_on[user]})
		else:
			group["unread"].append(row)
	for group in groups.values():
		group["read"].sort(key=lambda r: get_datetime(r["on"]))
		group["unread"].sort(key=lambda r: r["name"])
	return {
		"title": doc.title,
		"groups": sorted(groups.values(), key=lambda g: g["department"]),
		"other_companies": hidden,
		"read": len(people & set(read_on)),
		"total": len(people),
		"can_remind": is_current(doc) and not (doc.reminded_on and str(doc.reminded_on) >= frappe.utils.today()),
	}


# For the form --------------------------------------------------------------------


@frappe.whitelist()
def get_audience_choices():
	"""Companies, departments and roles for the picker. Read without the permissions on them, which ordinary employees do
	not have: names only, of the companies the viewer may look at."""
	_check_role()
	companies = _companies(frappe.session.user)
	if companies is None or is_manager():
		companies = frappe.get_all("Company", pluck="name", order_by="name asc")
	roles = frappe.get_all("Role", filters={"disabled": 0, "desk_access": 1, "name": ("not in", EVERYONE_ROLES)}, pluck="name", order_by="name asc")
	return {
		"companies": companies,
		"departments": visible_departments(),
		"roles": [{"value": r, "label": _(r)} for r in roles],
		"my_company": user_departments_and_company(frappe.session.user)[1],
	}


@frappe.whitelist()
def count_audience(scope: str | None = None, rows: str | list | None = None):
	"""How many people would get the post."""
	_check_role()
	rows = json.loads(rows) if isinstance(rows, str) else rows or []
	if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
		frappe.throw(_("Invalid audience"))
	return len(members(scope, rows, frappe.session.user))
