# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""The organisation as the whole app reads it: a person's departments (with concurrent posts, 兼務), superiors and
department heads (部署長). Employee and Department are ERPNext's; concurrent posts come from japan_hr_compliance when
it is installed."""

import frappe
from frappe.utils import cint, getdate, nowdate

CONCURRENT_POST = "JP Concurrent Post"


def has_concurrent_posts():
	return bool(frappe.db.exists("DocType", CONCURRENT_POST))


def active_concurrent_posts(employee, on=None):
	"""Concurrent posts (兼務) of the employee active on the day; empty when japan_hr_compliance is not installed."""
	if not employee or not has_concurrent_posts():
		return []
	on = getdate(on or nowdate())
	return [
		p
		for p in frappe.get_all(
			CONCURRENT_POST,
			filters={"employee": employee, "from_date": ("<=", on)},
			fields=["name", "department", "reports_to", "to_date"],
			order_by="from_date asc",
		)
		if p.department and (not p.to_date or getdate(p.to_date) >= on)
	]


def department_choices(employee):
	"""Departments the employee may apply for: their own first, then those of concurrent posts active today."""
	if not employee:
		return []
	own = frappe.db.get_value("Employee", employee, "department")
	choices = [own] if own else []
	for p in active_concurrent_posts(employee):
		if p.department not in choices:
			choices.append(p.department)
	return choices


def user_of_employee(employee):
	if not employee:
		return None
	emp = frappe.db.get_value("Employee", employee, ["user_id", "status"], as_dict=True)
	return emp.user_id if emp and emp.status == "Active" else None


def superior_of(user, level=1, department=None):
	"""The superior `level` steps up. With the department of a concurrent post, the first step is that post's reports-to."""
	current = user
	for i in range(max(cint(level), 1)):
		emp = frappe.db.get_value("Employee", {"user_id": current, "status": "Active"}, ["name", "department", "reports_to"], as_dict=True)
		if not emp:
			return None
		reports_to = emp.reports_to
		if i == 0 and department and department != emp.department:
			post = next((p for p in active_concurrent_posts(emp.name) if p.department == department), None)
			reports_to = post.reports_to if post else None
		current = user_of_employee(reports_to)
		if not current:
			return None
	return current


def head_of(department, level=1):
	"""The department head `level` steps up (部署長). A department without a head (or with an inactive one) is passed
	over to its parent; level 2 starts from the parent of the department whose head answered level 1."""
	current, user = department, None
	for _i in range(max(cint(level), 1)):
		user = None
		while current and not user:
			d = frappe.db.get_value("Department", current, ["department_head", "parent_department"], as_dict=True)
			if not d:
				return None
			user = user_of_employee(d.department_head)
			current = d.parent_department
		if not user:
			return None
	return user


def user_departments_and_company(user):
	emp = frappe.db.get_value(
		"Employee", {"user_id": user, "status": "Active"}, ["name", "company"], as_dict=True
	)
	if not emp:
		return [], None
	return department_choices(emp.name), emp.company


def within(departments, allowed):
	"""True when one of `departments` is one of `allowed` or below it in the department tree."""
	if not departments or not allowed:
		return False
	bounds = frappe.get_all("Department", filters={"name": ("in", allowed)}, fields=["lft", "rgt"])
	for d in frappe.get_all("Department", filters={"name": ("in", departments)}, fields=["lft", "rgt"]):
		if any(b.lft <= d.lft and d.rgt <= b.rgt for b in bounds):
			return True
	return False


def members_of(department, include_sub=True):
	"""Active employees with a user in the department (and those below it): their own department first, then the
	people who hold a concurrent post there. Rows: user, department, concurrent."""
	departments = [department]
	if include_sub and (bounds := frappe.db.get_value("Department", department, ["lft", "rgt"], as_dict=True)):
		departments = frappe.get_all("Department", filters={"lft": (">=", bounds.lft), "rgt": ("<=", bounds.rgt)}, pluck="name")
	people = {
		e.user_id: frappe._dict(user=e.user_id, department=e.department, concurrent=False)
		for e in frappe.get_all(
			"Employee",
			filters={"status": "Active", "department": ("in", departments), "user_id": ("is", "set")},
			fields=["user_id", "department"],
		)
	}
	if has_concurrent_posts():
		posts = [
			p
			for p in frappe.get_all(
				CONCURRENT_POST,
				filters={"department": ("in", departments), "from_date": ("<=", nowdate())},
				fields=["employee", "department", "to_date"],
			)
			if not p.to_date or getdate(p.to_date) >= getdate(nowdate())
		]
		users = dict(
			frappe.get_all(
				"Employee",
				filters={"status": "Active", "name": ("in", [p.employee for p in posts] or [""]), "user_id": ("is", "set")},
				fields=["name", "user_id"],
				as_list=True,
			)
		)
		for p in posts:
			if user := users.get(p.employee):
				people.setdefault(user, frappe._dict(user=user, department=p.department, concurrent=True))
	return list(people.values())


def concurrent_departments(employee=None):
	"""employee -> departments of their concurrent posts active today, of one employee or of everyone."""
	found = {}
	if has_concurrent_posts():
		filters = {"from_date": ("<=", nowdate()), **({"employee": employee} if employee else {})}
		for p in frappe.get_all(CONCURRENT_POST, filters=filters, fields=["employee", "department", "to_date"], order_by="from_date asc"):
			if p.department and (not p.to_date or getdate(p.to_date) >= getdate(nowdate())):
				posts = found.setdefault(p.employee, [])
				if p.department not in posts:
					posts.append(p.department)
	return found
