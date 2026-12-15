# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Who a post is for (掲示の宛先).

The audience is decided when someone reads, not when the post is published: a person who joins a department later can
read what is still there. The same rule is written twice, once for one post (`is_addressed`) and once as SQL for lists
(`visible_condition`); the tests compare them.

Whether the audience sees a post depends on its dates, not on the scheduler having run: RELEASED states only say that
nobody has to approve or publish it any more.
"""

import frappe
from frappe.utils import get_datetime, getdate, now_datetime

from japan_workplace.bulletin.doctype.bulletin_category.bulletin_category import (
	approvers_of,
	categories_to_approve,
	is_manager,
)
from japan_workplace.org import members_of, user_departments_and_company
from japan_workplace.rights import stored

RELEASED = ("Scheduled", "Published", "Closed")
# Everyone has these, so they would not narrow anything.
EVERYONE_ROLES = ("All", "Guest", "Desk User", "Administrator")
READ = ("read", "select", "print", "report", "export", None)


def _facts(user):
	"""What the rule needs to know of a person: departments (with concurrent posts) and those above them, company, roles."""
	departments, company = user_departments_and_company(user)
	above = set()
	for d in frappe.get_all("Department", filters={"name": ("in", departments or [""])}, fields=["lft", "rgt"]):
		above.update(frappe.get_all("Department", filters={"lft": ("<=", d.lft), "rgt": (">=", d.rgt)}, pluck="name"))
	return frappe._dict(departments=set(departments), above=above, company=company, roles=set(frappe.get_roles(user)))


def is_released(post):
	"""Its publishing time has come, and no approval is missing."""
	return post.status in RELEASED and bool(post.publish_on) and get_datetime(post.publish_on) <= now_datetime()


def is_current(post):
	"""On the board now, rather than under past posts."""
	return is_released(post) and post.status != "Closed" and not (post.expires_on and getdate(post.expires_on) < getdate())


def is_addressed(post, user):
	if post.audience_scope == "Everyone":
		return True
	if post.audience_scope != "Chosen":
		return False
	facts = _facts(user)
	for row in post.audience:
		if row.audience_type == "User" and row.audience == user:
			return True
		if row.audience_type == "Role" and row.audience in facts.roles:
			return True
		if row.audience_type == "Company" and row.audience == facts.company:
			return True
		if row.audience_type == "Department" and row.audience in (facts.above if row.include_sub else facts.departments):
			return True
	return False


def _in(values):
	return ", ".join(frappe.db.escape(v) for v in values) or "''"


def addressed_condition(user):
	facts = _facts(user)
	post = "`tabBulletin Post`"
	return f"""({post}.audience_scope = 'Everyone' or ({post}.audience_scope = 'Chosen' and exists (
		select 1 from `tabBulletin Audience` a where a.parent = {post}.name and a.parenttype = 'Bulletin Post' and (
			(a.audience_type = 'User' and a.audience = {frappe.db.escape(user)})
			or (a.audience_type = 'Role' and a.audience in ({_in(facts.roles)}))
			or (a.audience_type = 'Company' and a.audience = {frappe.db.escape(facts.company or "")} and a.audience != '')
			or (a.audience_type = 'Department' and a.include_sub = 1 and a.audience in ({_in(facts.above)}))
			or (a.audience_type = 'Department' and a.include_sub = 0 and a.audience in ({_in(facts.departments)}))))))"""


def released_condition():
	post = "`tabBulletin Post`"
	return f"({post}.status in ({_in(RELEASED)}) and {post}.publish_on <= {frappe.db.escape(str(now_datetime()))})"


def current_condition():
	post = "`tabBulletin Post`"
	today = frappe.db.escape(str(getdate()))
	return f"({released_condition()} and {post}.status != 'Closed' and ({post}.expires_on is null or {post}.expires_on >= {today}))"


def visible_condition(user):
	"""Posts the user may read, for anyone but a manager."""
	post, u = "`tabBulletin Post`", frappe.db.escape(user)
	waiting = categories_to_approve(user)
	return (
		f"({post}.sender = {u} or {post}.approved_by = {u} "
		f"or ({post}.status = 'Pending Approval' and {post}.category in ({_in(waiting)})) "
		f"or ({released_condition()} and {addressed_condition(user)}))"
	)


# The people of a post ----------------------------------------------------------


def members(scope, rows, sender=None):
	"""Enabled desk users the audience is made of, without the sender."""
	enabled = set(
		frappe.get_all("User", filters={"enabled": 1, "user_type": "System User", "name": ("not in", ("Administrator", "Guest"))}, pluck="name")
	)
	users = set()
	if scope == "Everyone":
		users = enabled
	elif scope == "Chosen":
		for row in rows:
			row = frappe._dict(row if isinstance(row, dict) else row.as_dict())
			if not row.audience:
				continue
			if row.audience_type == "User":
				users.add(row.audience)
			elif row.audience_type == "Role":
				users.update(frappe.get_all("Has Role", filters={"role": row.audience, "parenttype": "User"}, pluck="parent"))
			elif row.audience_type == "Company":
				users.update(
					frappe.get_all("Employee", filters={"company": row.audience, "status": "Active", "user_id": ("is", "set")}, pluck="user_id")
				)
			elif row.audience_type == "Department":
				users.update(m.user for m in members_of(row.audience, bool(int(row.include_sub or 0))))
	return (users & enabled) - {sender}


# Permission hooks --------------------------------------------------------------


def _stored_audience(name):
	return frappe.get_all(
		"Bulletin Audience", filters={"parent": name, "parenttype": "Bulletin Post"}, fields=["audience_type", "audience", "include_sub"]
	)


def has_permission(doc, ptype=None, user=None, debug=False):
	"""Desk Users hold the rights on the DocType; here they are narrowed to their own posts, and reading to the audience."""
	user = user or frappe.session.user
	if is_manager(user) or doc.is_new():
		return True
	now = stored(doc, "sender", "status", "approved_by", "category", "audience_scope", "publish_on", "first_published_on")
	if ptype in READ:
		return (
			user in (now.sender, now.approved_by)
			or (is_released(now) and is_addressed(now.update(audience=_stored_audience(doc.name)), user))
			or (now.status == "Pending Approval" and user in approvers_of(frappe.get_cached_doc("Bulletin Category", now.category), now.sender))
		)
	if user != now.sender:
		return False
	if ptype == "delete":
		return now.status == "Draft" and not now.first_published_on
	if ptype == "write":
		# What is being approved, or was approved and is not out yet, must stay what the approver reads.
		return not (now.status == "Pending Approval" or (now.status == "Scheduled" and now.approved_by))
	return ptype == "create"


def get_permission_query_conditions(user=None, doctype=None):
	user = user or frappe.session.user
	return "" if is_manager(user) else visible_condition(user)


def _of_visible_posts(table, type_field, name_field, user):
	user = user or frappe.session.user
	if is_manager(user):
		return ""
	return (
		f"(ifnull(`{table}`.{type_field}, '') != 'Bulletin Post' or `{table}`.owner = {frappe.db.escape(user)} "
		f"or `{table}`.{name_field} in (select `tabBulletin Post`.name from `tabBulletin Post` where {visible_condition(user)}))"
	)


def file_query_conditions(user=None, doctype=None):
	"""Opening an attachment asks the post; the list of files does not, and would show the names of the files."""
	return _of_visible_posts("tabFile", "attached_to_doctype", "attached_to_name", user)


def comment_query_conditions(user=None, doctype=None):
	return _of_visible_posts("tabComment", "reference_doctype", "reference_name", user)


# Document events ---------------------------------------------------------------


def validate_file(doc, method=None):
	"""A public file can be opened by anyone who has its address, so a post takes private ones only."""
	if doc.attached_to_doctype != "Bulletin Post" or doc.is_private or doc.is_folder:
		return
	if not (doc.file_url or "").startswith(("http://", "https://")):
		frappe.throw(frappe._("Attach it as a private file. A public file could be opened by people the post is not for."))


def validate_comment(doc, method=None):
	if doc.reference_doctype != "Bulletin Post" or doc.comment_type != "Comment" or not doc.is_new():
		return
	post = frappe.get_doc("Bulletin Post", doc.reference_name)
	if not is_released(post):
		# The readers would see it once the post is out.
		frappe.throw(frappe._("Comments can be written after the post is published"))
	if not post.allow_comments:
		frappe.throw(frappe._("This post does not take comments"))
