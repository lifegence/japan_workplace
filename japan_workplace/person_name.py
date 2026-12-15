# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Japanese names with the family name first (佐藤 健), as they are written in Japan.

Frappe and ERPNext join First Name and Last Name in that order, which turns 佐藤 健 into 健 佐藤. The full names they
store are read by every list, report and app, so they are corrected where they are made: in User and Employee. Only
names whose family name is written in kanji, hiragana or hangul are turned around; John Smith and ジョン スミス stay as
they are. Can be switched off in Japan Workplace Settings.
"""

import re

import frappe
from frappe.utils import cint

SETTINGS = "Japan Workplace Settings"
FIELD = "family_name_first"
# Kanji, hiragana and hangul. Not katakana: a family name in katakana is a foreign one, written as in its own language.
FAMILY_FIRST = re.compile("[々ぁ-ゟ㐀-䶿一-鿿豈-﫿가-힯]")
PARTS = ("first_name", "middle_name", "last_name")


def is_on():
	# Read without the DocType: users are also saved while an update is half done and the field is not there yet.
	value = frappe.db.get_value("Singles", {"doctype": SETTINGS, "field": FIELD}, "value", order_by=None)
	return value is None or bool(cint(value))


def joined(first, middle, last):
	return " ".join(p for p in (first, middle, last) if p)


def written(first, middle, last):
	"""The full name as it is written: the family name first for Japanese names, when that is switched on."""
	if last and FAMILY_FIRST.search(last) and is_on():
		return joined(last, middle, first)
	return joined(first, middle, last)


def parts_of_user(user, first, middle, last):
	"""The name fields of a user, put right when ERPNext filled them from the employee.

	It splits the employee's full name at the spaces and takes the first word for the first name. That no longer holds
	with the family name first, nor when the whole name was entered as the first name."""
	if not is_on() or not last or not frappe.db.exists("DocType", "Employee"):
		return first, middle, last
	e = frappe.db.get_value("Employee", {"user_id": user}, ["employee_name", *PARTS], as_dict=True)
	if e and joined(first, middle, last) == e.employee_name != written(first, middle, last):
		return e.first_name, e.middle_name, e.last_name
	return first, middle, last


class EmployeeName:
	"""Mixed into Employee."""

	def set_employee_name(self):
		self.employee_name = written(*(self.get(p) for p in PARTS))


class UserName:
	"""Mixed into User."""

	def set_full_name(self):
		self.first_name, self.middle_name, self.last_name = parts_of_user(self.name, *(self.get(p) for p in PARTS))
		self.full_name = written(*(self.get(p) for p in PARTS))


def update_existing():
	"""Write the names that are already stored in the order that now applies. Names copied into other documents (the
	applicant of a ringi that was already made, for example) stay as they were."""
	for e in frappe.get_all("Employee", fields=["name", "employee_name", *PARTS]):
		name = written(*(e[p] for p in PARTS))
		if name and name != e.employee_name:
			frappe.db.set_value("Employee", e.name, "employee_name", name, update_modified=False)
	for u in frappe.get_all("User", fields=["name", "full_name", *PARTS]):
		parts = parts_of_user(u.name, *(u[p] for p in PARTS))
		name = written(*parts)
		if name and (name != u.full_name or parts != tuple(u[p] for p in PARTS)):
			frappe.db.set_value("User", u.name, {**dict(zip(PARTS, parts, strict=True)), "full_name": name}, update_modified=False)
			frappe.clear_cache(user=u.name)
	frappe.cache.delete_value("users_for_mentions")


def full_name(user):
	"""The stored full name. frappe.utils.get_fullname joins the first and the last name by itself."""
	return (user and frappe.get_cached_value("User", user, "full_name")) or user


class FullNames(dict):
	def get(self, user, default=None):
		return full_name(user) or default


def use_stored_names(*args, **kwargs):
	"""Before each request and job: let frappe.utils.get_fullname, which Frappe's own notifications and comments use,
	find the stored names in the place where it keeps the names it has looked up."""
	frappe.local.fullnames = FullNames()
