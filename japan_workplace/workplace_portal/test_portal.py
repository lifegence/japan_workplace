# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import json
import unittest
from unittest.mock import patch

import frappe
from frappe.apps import get_apps
from frappe.desk.query_report import run as run_report
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from japan_workplace.bulletin.doctype.bulletin_post.test_bulletin_post import make as make_post
from japan_workplace.bulletin.doctype.bulletin_post.test_bulletin_post import make_category
from japan_workplace.org import CONCURRENT_POST, has_concurrent_posts
from japan_workplace.ringi.doctype.ringi.test_ringi import as_user
from japan_workplace.ringi.report.my_approval_tasks.my_approval_tasks import execute as my_tasks
from japan_workplace.schedule import sources
from japan_workplace.schedule.test_schedule import ADMIN, FOREIGN, MATE, ME, SECRET, THIRD, add_event, settings
from japan_workplace.schedule.test_schedule_api import clean, make_department, make_people
from japan_workplace.workplace_portal import directory, home

PRIVATE = {"cell_number": "090-0000-1111", "personal_email": "private@example.com", "current_address": "PRIVATE-ADDRESS", "bank_ac_no": "PRIVATE-BANK"}
NAMES = {ME: "試験 太郎", MATE: "試験 花子", THIRD: "試験　次郎", FOREIGN: "他社 花子"}


def employee(user):
	return frappe.db.get_value("Employee", {"user_id": user})


def make_layout(name, **kw):
	if frappe.db.exists("Workplace Home Layout", name):
		frappe.delete_doc("Workplace Home Layout", name, force=True)
	return frappe.get_doc({"doctype": "Workplace Home Layout", "layout_name": name, "parts": [{"part": "Waiting for Me", "column": "Left"}], **kw}).insert()


class Portal(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_people(cls)

	def setUp(self):
		clean()
		for e in frappe.get_all("Employee", {"user_id": ("in", (ME, MATE, THIRD, FOREIGN))}, ["name", "user_id"]):
			values = {"jw_hide_from_directory": 0, "jw_extension": None, "jw_work_mobile": None, "company_email": None, "image": None, "reports_to": None}
			frappe.db.set_value("Employee", e.name, {**values, "employee_name": NAMES[e.user_id]})
		frappe.db.set_value(
			"Employee",
			employee(MATE),
			{"jw_extension": "4321", "jw_work_mobile": "080-9999-0000", "company_email": "mate@co.example", "reports_to": employee(THIRD), **PRIVATE},
		)

	def tearDown(self):
		frappe.set_user("Administrator")


class TestDirectory(Portal):
	def find(self, txt=None, user=ME, **kw):
		return as_user(user, directory.get_people, txt, **kw)

	def ids(self, *args, **kw):
		return {p["id"] for p in self.find(*args, **kw)["people"]}

	def test_only_the_chosen_fields(self):
		person = as_user(ME, directory.get_person, employee(MATE))
		self.assertEqual((person["extension"], person["work_mobile"], person["email"]), ("4321", "080-9999-0000", "mate@co.example"))
		self.assertIsNone(person["superior"])  # HR data: see test_superior_only_for_hr_and_self
		self.assertEqual(
			set(person),
			{"id", "full_name", "kana", "image", "department", "concurrent", "designation", "extension", "company", "branch", "superior",
			"email", "work_mobile", "user", "me", "chat", "today", "now"},
		)  # fmt: skip
		report = as_user(ME, run_report, "Employee Directory", filters={"search": "4321"})
		self.assertEqual(len(report["result"]), 1)
		text = json.dumps([person, self.find(), report["result"]], default=str)
		for value in PRIVATE.values():
			self.assertNotIn(value, text)

	def test_superior_only_for_hr_and_self(self):
		mate, third = employee(MATE), employee(THIRD)
		superior = lambda user: as_user(user, directory.get_person, mate)["superior"]  # noqa: E731
		reported = lambda user: as_user(user, run_report, "Employee Directory", filters={"search": "4321"})["result"][0]["superior"]  # noqa: E731
		self.assertIsNone(superior(ME))  # a colleague
		self.assertIsNone(reported(ME))
		self.assertEqual(superior(MATE)["id"], third)  # themselves
		self.assertEqual(superior(ADMIN)["id"], third)  # System Manager
		self.assertEqual(reported(ADMIN), NAMES[THIRD])
		if frappe.db.exists("Role", "HR User"):
			user = frappe.get_doc("User", ME)
			user.add_roles("HR User")
			self.addCleanup(lambda: frappe.get_doc("User", ME).remove_roles("HR User"))
			self.assertEqual(superior(ME)["id"], third)
			self.assertEqual(reported(ME), NAMES[THIRD])

	def test_search(self):
		mate = employee(MATE)
		for txt in ("花子", "試験花子", "４３２１", "mate@co", "SC Division 花子"):
			self.assertIn(mate, self.ids(txt), txt)
		self.assertNotIn(mate, self.ids("次郎"))
		self.assertEqual(self.ids("090-0000-1111"), set())  # a private number finds no one either
		self.assertEqual(self.ids(department=self.division), {employee(ME), mate})
		self.assertEqual(self.ids(department=self.division, include_sub=0), {mate})

	def test_departments_without_people_are_not_offered(self):
		empty = make_department("SC Empty")
		offered = lambda: [d["value"] for d in self.find()["departments"]]  # noqa: E731
		self.assertNotIn(empty, offered())
		self.assertIn(self.other, offered())
		self.assertIn(self.division, offered())
		self.addCleanup(frappe.db.set_value, "Employee", employee(MATE), "department", self.division)
		frappe.db.set_value("Employee", employee(MATE), "department", self.section)
		self.assertIn(self.division, offered())  # no one in it, but someone below it
		self.addCleanup(frappe.db.set_value, "Employee", {"department": self.other}, "jw_hide_from_directory", 0)
		frappe.db.set_value("Employee", {"department": self.other}, "jw_hide_from_directory", 1)
		self.assertNotIn(self.other, offered())

	def test_kana(self):
		self.assertEqual(directory._plain("すずき　ﾊﾅｺ"), directory._plain("スズキ ハナコ"))

	def test_who_is_listed(self):
		self.assertNotIn(employee(FOREIGN), self.ids())
		self.assertRaises(frappe.DoesNotExistError, as_user, ME, directory.get_person, employee(FOREIGN))
		settings(show_other_companies=1)
		self.assertIn(employee(FOREIGN), self.ids())
		settings(show_other_companies=0)
		frappe.db.set_value("Employee", employee(THIRD), "jw_hide_from_directory", 1)
		self.assertNotIn(employee(THIRD), self.ids())
		self.assertRaises(frappe.DoesNotExistError, as_user, ME, directory.get_person, employee(THIRD))
		self.assertIsNone(as_user(ME, directory.get_person, employee(MATE))["superior"])  # not by the back door
		frappe.db.set_value("Employee", employee(MATE), "status", "Left")
		self.addCleanup(frappe.db.set_value, "Employee", employee(MATE), "status", "Active")
		self.assertNotIn(employee(MATE), self.ids())

	def test_private_photo_is_not_sent(self):
		for image, shown in (("/private/files/a.png", None), ("/files/a.png", "/files/a.png")):
			frappe.db.set_value("Employee", employee(MATE), "image", image)
			self.assertEqual(as_user(ME, directory.get_person, employee(MATE))["image"], shown)

	def test_guests_and_website_users_are_refused(self):
		for call in (directory.get_people, home.get_layout):
			self.assertRaises(frappe.PermissionError, as_user, "Guest", call)

	@unittest.skipUnless(frappe.db and has_concurrent_posts(), "japan_hr_compliance is not installed")
	def test_concurrent_posts(self):
		doc = frappe.get_doc({"doctype": CONCURRENT_POST, "employee": employee(THIRD), "department": self.section, "from_date": add_days(nowdate(), -5)})
		doc.name = "SC-CONCURRENT"
		doc.db_insert()
		self.addCleanup(frappe.db.delete, CONCURRENT_POST, {"name": doc.name})
		self.assertIn(employee(THIRD), self.ids(department=self.section))
		self.assertEqual(as_user(ME, directory.get_person, employee(THIRD))["concurrent"], ["SC Section"])

	@unittest.skipUnless(frappe.db and frappe.db.exists("DocType", "Leave Application"), "hrms is not installed")
	def test_leave_without_the_reason(self):
		leave = frappe.get_doc(
			{"doctype": "Leave Application", "employee": employee(MATE), "leave_type": "SC-SICK", "description": "SC-REASON", "from_date": nowdate(),
			"to_date": nowdate(), "status": "Approved", "docstatus": 1, "company": "RG Test Co"}
		)  # fmt: skip
		leave.name = "SC-LEAVE-PORTAL"
		leave.db_insert()
		person = as_user(ME, directory.get_person, employee(MATE))
		self.assertEqual(person["today"], ["Day Off"])
		colleagues = as_user(THIRD, home.get_part, "Department Today")
		self.assertEqual(colleagues["total"], 0)  # another department
		frappe.db.set_value("Employee", employee(ME), "department", self.division)
		self.addCleanup(frappe.db.set_value, "Employee", employee(ME), "department", self.section)
		colleagues = as_user(ME, home.get_part, "Department Today")
		self.assertEqual([r["label"] for r in colleagues["rows"]], ["Day Off"])
		text = json.dumps([person, colleagues], default=str)
		self.assertNotIn("SC-SICK", text)
		self.assertNotIn("SC-REASON", text)


class TestHome(Portal):
	def setUp(self):
		super().setUp()
		frappe.db.delete("ToDo", {"allocated_to": ("like", "sc-%")})
		for name in frappe.get_all("Workplace Home Layout", pluck="name"):
			frappe.delete_doc("Workplace Home Layout", name, force=True)

	def part(self, name, user=ME, **kw):
		return as_user(user, home.get_part, name, **kw)

	def parts(self, viewer=ME, of=None):
		return {p["part"]: p for p in as_user(viewer, home.get_layout, of)["parts"]}

	def test_standard_layout(self):
		parts = self.parts()
		self.assertTrue({"Today's Schedule", "Waiting for Me", "Announcements", "My ToDo", "Quick Actions"} <= set(parts))
		self.assertNotIn("Links", parts)  # nothing is set
		self.assertNotIn("Figures", parts)
		self.assertIn("Department Today", parts)  # whereabouts set by people themselves, even without HRMS
		self.assertIn("Phone Messages", parts)

	def test_the_layout_with_the_highest_priority_for_the_person(self):
		make_layout("SC Everyone", priority=1)
		make_layout("SC Section", priority=5, targets=[{"target_type": "Department", "target": self.division, "include_sub": 1}])
		make_layout("SC Off", priority=9, disabled=1)
		used = lambda user: as_user(user, home.get_layout)["layout"]  # noqa: E731
		self.assertEqual((used(ME), used(MATE), used(THIRD)), ("SC Section", "SC Section", "SC Everyone"))
		self.assertEqual(as_user(ADMIN, home.get_layout, ME)["layout"], "SC Section")
		self.assertRaises(frappe.PermissionError, as_user, ME, home.get_layout, MATE)

	def test_links_are_shown_to_those_who_can_open_them(self):
		make_layout(
			"SC Links",
			parts=[{"part": "Links", "column": "Left"}, {"part": "Figures", "column": "Left"}],
			links=[{"label": "Rules", "url": "/files/rules.pdf"}, {"label": "Users", "document_type": "User Type"}],
			cards=[{"number_card": self.make_card("User Type")}],
		)
		self.assertEqual([i["label"] for i in self.parts()["Links"]["items"]], ["Rules"])
		self.assertNotIn("Figures", self.parts())
		self.assertEqual(len(self.parts(ADMIN)["Links"]["items"]), 2)
		self.assertIn("Figures", self.parts(ADMIN))
		self.assertNotIn("Figures", self.parts(ADMIN, of=ME))  # the preview shows what the person gets

	def make_card(self, doctype):
		name = f"SC Card {doctype}"
		if not frappe.db.exists("Number Card", name):
			frappe.get_doc({"doctype": "Number Card", "label": name, "name": name, "type": "Document Type", "document_type": doctype, "function": "Count", "filters_json": "[]", "is_public": 1}).insert()
		return frappe.db.get_value("Number Card", {"label": name})

	def test_unsafe_addresses_are_refused(self):
		for url in ("javascript:alert(1)", "//evil.example", "/\\evil.example", "data:text/html,x", ""):
			with self.assertRaises(frappe.ValidationError, msg=url):
				make_layout("SC Bad", links=[{"label": "x", "url": url}])

	def test_todays_schedule_is_my_own(self):
		add_event(ME, f"{nowdate()} 23:00:00", f"{nowdate()} 23:30:00", subject="Mine")
		add_event(MATE, f"{nowdate()} 22:00:00", f"{nowdate()} 22:30:00")
		rows = self.part("Today's Schedule")["rows"]
		self.assertEqual([(r["label"], r["doctype"]) for r in rows], [("Mine", "Event")])
		with patch.object(sources, "SOURCES", (("Events", lambda *a: 1 / 0, None),)):
			self.assertTrue(self.part("Today's Schedule")["unread_sources"])  # an empty day must not look like a free one

	def test_counts_agree_with_the_report(self):
		category = make_category("SC Home Approved", requires_approval=1, approver=MATE)
		post = make_post(ME, category=category.name)
		for user, task in ((MATE, "Waiting for Me"), (ME, "My Requests")):
			rows = self.part(task, user)
			self.assertIn(post.name, [r["document"] for r in rows["rows"]])
			self.assertEqual(self.part("Waiting for Me", user)["total"] + self.part("My Requests", user)["total"], len(as_user(user, my_tasks)[1]))
		self.assertNotIn(post.name, [r["document"] for r in self.part("My Requests", THIRD)["rows"]])
		step = next(r for r in self.part("My Requests")["rows"] if r["document"] == post.name)["current_step"]
		self.assertIn(frappe.utils.get_fullname(MATE), step)

	def test_announcements(self):
		make_category("SC Home News")
		make_category("BB Test Open")
		frappe.db.delete("Bulletin Post", {"sender": ("like", "sc-%")})
		hidden = make_post(ME, category="SC Home News", audience=[("User", THIRD)])
		normal = make_post(ME, category="SC Home News")
		important = make_post(ME, category="SC Home News", important=1)
		names = [r.name for r in self.part("Announcements", MATE, rows=20)["rows"]]
		self.assertNotIn(hidden.name, names)
		self.assertLess(names.index(important.name), names.index(normal.name))

	def test_todo(self):
		make = lambda **kw: frappe.get_doc({"doctype": "ToDo", "allocated_to": ME, "status": "Open", **kw}).insert(ignore_permissions=True)  # noqa: E731
		make(description="<b>Later</b>", date=add_days(nowdate(), 3))
		make(description="No date").db_set("date", None)
		make(description="Late", date=add_days(nowdate(), -1))
		rows = self.part("My ToDo")["rows"]
		self.assertEqual([(r["text"], r["late"]) for r in rows], [("Late", True), ("Later", False), ("No date", False)])
		self.assertEqual(len(self.part("My ToDo", rows=1)["rows"]), 1)
		waiting = [{"document_type": "User", "document": ME}]
		make(description="Approve it", reference_type="User", reference_name=ME)
		with patch.object(home, "waiting_tasks", return_value=waiting):
			self.assertNotIn("Approve it", [r["text"] for r in self.part("My ToDo")["rows"]])

	def test_no_one_away_where_employees_have_no_user(self):
		third = employee(THIRD)
		frappe.db.set_value("Employee", third, "user_id", None)
		self.addCleanup(frappe.db.set_value, "Employee", third, "user_id", THIRD)
		self.assertEqual(self.part("Department Today")["rows"], [])
		self.assertNotIn("failed", self.part("Department Today"))

	def test_a_broken_part_says_so(self):
		with patch.dict(home.PARTS, {"My ToDo": lambda *a: 1 / 0}):
			self.assertTrue(self.part("My ToDo")["failed"])
		self.assertRaises(frappe.ValidationError, self.part, "Salaries")


class TestAppsScreen(Portal):
	def apps(self, user):
		frappe.local.request_cache.clear()
		return [a["name"] for a in as_user(user, get_apps)]

	def test_everyone_in_the_desk_sees_the_app(self):
		self.assertNotIn("System Manager", frappe.get_roles(ME))
		self.assertIn("japan_workplace", self.apps(ME))
		self.assertNotIn("japan_workplace", self.apps("Guest"))
