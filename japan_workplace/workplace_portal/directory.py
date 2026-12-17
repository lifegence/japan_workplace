# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Employee directory (社員名簿): who works here, and how to reach them.

Ordinary employees cannot read Employee, which also holds bank accounts, families and private addresses. So nothing
here widens that permission: these functions read a fixed list of fields and build their answers field by field, and no
argument can ask for another one. Left out on purpose: the standard "Mobile" field (usually a private number; the
company's phone has a field of its own), the preferred and personal e-mail addresses, and the leave type.

The reporting line (上長) is HR data rather than a way to reach someone: it is sent only to HR (and System Managers) and
to the person themselves.
"""

import unicodedata

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, cint, getdate, now_datetime, nowdate

from japan_workplace.org import concurrent_departments
from japan_workplace.schedule.api import _check_role, _companies, departments_with
from japan_workplace.schedule.visibility import schedule_of

PAGE_SIZE = 50
FIELDS = (
	"name", "user_id", "employee_name", "image", "company", "department", "designation", "branch", "reports_to",
	"company_email", "jw_extension", "jw_work_mobile",
)  # fmt: skip
KANA = ("jp_last_name_kana", "jp_first_name_kana")  # japan_hr_compliance
HR_ROLES = {"HR Manager", "HR User", "System Manager"}


def _plain(text):
	"""For comparing: full and half width, hiragana and katakana, upper and lower case, and spaces make no difference."""
	text = unicodedata.normalize("NFKC", str(text or "")).lower()
	return "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in text if not c.isspace())


def _employees():
	"""Active employees the viewer may look at, without those who are not to be listed."""
	kana = [k for k in KANA if frappe.get_meta("Employee").has_field(k)]
	filters = {"status": "Active", "jw_hide_from_directory": 0}
	companies = _companies(frappe.session.user)
	if companies is not None:
		filters["company"] = ("in", companies or [""])
	rows = frappe.get_all("Employee", filters=filters, fields=[*FIELDS, *kana])
	for e in rows:
		e.kana = " ".join(filter(None, (e.get(k) for k in kana)))
	return rows


def _posts_of_listed():
	concurrent = concurrent_departments()
	return {d for e in _employees() for d in (e.department, *concurrent.get(e.name, ())) if d}


def _department_info():
	return {d.name: d for d in frappe.get_all("Department", fields=["name", "department_name", "lft", "rgt"])}


def search(text=None, department=None, include_sub=1):
	"""(employee, their departments) of everyone who matches, in the order of the departments and names. Each word has to
	be found in the name, the kana, a department, the extension or the e-mail address."""
	departments = _department_info()
	concurrent = concurrent_departments()
	wanted = None
	if department:
		at = departments.get(department)
		wanted = {department}
		if at and cint(include_sub):
			wanted = {d.name for d in departments.values() if at.lft <= d.lft and d.rgt <= at.rgt}
	words = [_plain(word) for word in (text or "").split()][:5]
	found = []
	for e in _employees():
		posts = [d for d in concurrent.get(e.name, ()) if d != e.department]
		if wanted is not None and not wanted & {e.department, *posts}:
			continue
		names = [departments[d].department_name for d in (e.department, *posts) if d in departments]
		if words:
			texts = [_plain(t) for t in (e.employee_name, e.kana, e.jw_extension, e.company_email, *names)]
			if not all(any(word in t for t in texts) for word in words):
				continue
		found.append((e, posts))
	place = lambda e: departments[e.department].lft if e.department in departments else 10**9  # noqa: E731
	found.sort(key=lambda r: (place(r[0]), _plain(r[0].kana or r[0].employee_name), r[0].name))
	return found, departments


def _row(e, posts, departments):
	label = lambda d: departments[d].department_name or d if d in departments else d  # noqa: E731
	return {
		"id": e.name,
		"full_name": e.employee_name,
		"kana": e.kana,
		"image": _image(e),
		"department": label(e.department) if e.department else None,
		"concurrent": [label(d) for d in posts],
		"designation": e.designation,
		"extension": e.jw_extension,
	}


def sees_superior(e):
	"""Whether the viewer may see whom the employee reports to: HR, and the employee themselves."""
	return bool(e.user_id and e.user_id == frappe.session.user) or bool(HR_ROLES & set(frappe.get_roles()))


def _image(e):
	"""The photo, if colleagues can open it: a private file belongs to the Employee, which they cannot read."""
	image = e.image or (e.user_id and frappe.get_cached_value("User", e.user_id, "user_image"))
	return image if image and not image.startswith("/private/") else None


@frappe.whitelist()
def get_people(txt: str | None = None, department: str | None = None, include_sub: int = 1, start: int = 0):
	_check_role()
	found, departments = search(txt, department, include_sub)
	start = max(cint(start), 0)
	page = found[start : start + PAGE_SIZE]
	now = _now([e.user_id for e, _posts in page if e.user_id])
	return {
		"people": [{**_row(e, posts, departments), "now": now.get(e.user_id)} for e, posts in page],
		"total": len(found),
		"departments": departments_with(_posts_of_listed()),
		# Someone who is not an employee belongs to no company and sees no one. The page says why.
		"not_employee": _companies(frappe.session.user) == [],
	}


@frappe.whitelist()
def get_person(name: str):
	_check_role()
	listed = {e.name: e for e in _employees()}
	e = listed.get(name)
	if not e:
		frappe.throw(_("This person is not in the directory"), frappe.DoesNotExistError)
	departments = _department_info()
	posts = [d for d in concurrent_departments(name).get(name, ()) if d != e.department]
	superior = listed.get(e.reports_to) if sees_superior(e) else None
	user = e.user_id if e.user_id and frappe.db.get_value("User", e.user_id, "enabled") else None
	return {
		**_row(e, posts, departments),
		"company": e.company,
		"branch": e.branch,
		"superior": {"id": superior.name, "full_name": superior.employee_name} if superior else None,
		"email": e.company_email,
		"work_mobile": e.jw_work_mobile,
		"user": user,
		"me": user == frappe.session.user,
		"chat": bool(user) and user != frappe.session.user and _can_chat(user),
		"today": _today(user) if user else [],
		"now": _now([user]).get(user) if user else None,
	}


WHEREABOUTS = ("Leave", "Attendance Requests", "Whereabouts")


def _now(users):
	"""user -> where they are now (their own whereabouts, or leave / at home / out from HRMS), for the list."""
	start = now_datetime()
	entries, _failed = schedule_of(users, start, add_to_date(start, seconds=1), only=WHEREABOUTS)
	found = {}
	for e in sorted(entries, key=lambda e: e.kind != "whereabouts"):  # what the person set says most
		found.setdefault(e.person, e.label)
	return found


def _today(user):
	"""Where the person is today, as the group schedule says it: never why."""
	entries, _failed = schedule_of([user], nowdate(), add_days(getdate(), 1), only=WHEREABOUTS)
	return list(dict.fromkeys(e.label for e in entries))


def _can_chat(user):
	if "raven" not in frappe.get_installed_apps():
		return False
	return frappe.db.count("Raven User", {"user": ("in", (user, frappe.session.user)), "enabled": 1}) == 2
