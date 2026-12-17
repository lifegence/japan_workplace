# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import json
import unittest
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import create_repeats, reschedule
from japan_workplace.facility_booking.doctype.facility_booking.test_facility_booking import make_facility
from japan_workplace.org import has_concurrent_posts, members_of
from japan_workplace.ringi.doctype.ringi.test_ringi import as_user, make_employee, make_user
from japan_workplace.schedule import api, participants
from japan_workplace.schedule.test_schedule import ADMIN, FOREIGN, MATE, ME, SECRET, THIRD, add_event, settings

DAY = "2027-02-02"
WEBSITE = "sc-website@example.com"


def make_department(name, parent=None, is_group=0):
	found = frappe.db.get_value("Department", {"department_name": name})
	if found:
		return found
	doc = frappe.get_doc(
		{"doctype": "Department", "department_name": name, "company": "RG Test Co", "parent_department": parent or "All Departments", "is_group": is_group}
	)
	doc.flags.ignore_links = doc.flags.ignore_validate = True
	return doc.insert(ignore_permissions=True).name


def create(user=ME, **kw):
	args = {"subject": SECRET, "start": f"{DAY} 10:00:00", "end": f"{DAY} 11:00:00", **kw}
	return as_user(user, api.create_schedule, **args)


def view(user=ME, **kw):
	return as_user(user, api.get_schedule, **{"start": DAY, **kw})


def make_people(cls):
	for u in (ME, MATE, THIRD, FOREIGN):
		make_user(u)
	make_user(ADMIN, ["System Manager"])
	if not frappe.db.exists("Company", "RG Test Co"):
		company = frappe.get_doc({"doctype": "Company", "company_name": "RG Test Co", "abbr": "RGT", "default_currency": "JPY"})
		company.name = "RG Test Co"
		company.db_insert()
	cls.division = make_department("SC Division", is_group=1)
	cls.section = make_department("SC Section", cls.division)
	cls.other = make_department("SC Other")
	for u, d in ((ME, cls.section), (MATE, cls.division), (THIRD, cls.other), (ADMIN, cls.other)):
		frappe.db.set_value("Employee", make_employee(u), {"department": d, "status": "Active", "company": "RG Test Co"})
	frappe.db.set_value("Employee", make_employee(FOREIGN), {"company": "SC Other Co", "department": cls.section})


def clean():
	frappe.set_user("Administrator")
	frappe.db.delete("Event", {"owner": ("like", "sc-%")})
	frappe.db.delete("Facility Booking", {"booked_by": ("like", "sc-%")})
	frappe.db.delete("Schedule Group", {"owner": ("like", "sc-%")})
	frappe.db.delete("Notification Log", {"for_user": ("like", "sc-%")})
	for doctype in ("Leave Application", "Attendance Request", "Internal Meeting"):
		if frappe.db.exists("DocType", doctype):
			frappe.db.delete(doctype, {"name": ("like", "SC-%")})
	settings(schedule_visibility="Busy Only", show_other_companies=0)


class TestScheduleApi(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_people(cls)

	def setUp(self):
		clean()

	def tearDown(self):
		frappe.set_user("Administrator")

	def users(self, data):
		return [p["user"] for p in data["people"]]

	# Whose schedules ------------------------------------------------------------

	def test_department_with_and_without_sub(self):
		# The viewer first, and never someone of another company, though FOREIGN sits in the same department.
		self.assertEqual(self.users(view(department=self.division)), [ME, MATE])
		self.assertEqual(self.users(view(department=self.division, include_sub=0)), [MATE])

	def test_everyone(self):
		users = self.users(view())
		self.assertEqual(users[0], ME)
		self.assertTrue({MATE, THIRD} <= set(users))
		self.assertNotIn(FOREIGN, users)

	@unittest.skipUnless(has_concurrent_posts(), "japan_hr_compliance is not installed")
	def test_concurrent_post(self):
		post = frappe.get_doc({"doctype": "JP Concurrent Post", "employee": make_employee(THIRD), "department": self.section, "from_date": "2020-01-01"})
		post.name = "SC-POST"
		post.db_insert()
		self.assertIn((THIRD, True), [(m.user, m.concurrent) for m in members_of(self.division)])
		[p] = [p for p in view(department=self.division)["people"] if p["user"] == THIRD]
		self.assertTrue(p["concurrent"])
		self.assertEqual(p["department"], "SC Section")
		frappe.db.set_value("JP Concurrent Post", "SC-POST", "to_date", "2020-12-31")
		self.assertNotIn(THIRD, self.users(view(department=self.division)))

	def test_pages(self):
		with patch.object(api, "PAGE_SIZE", 2):
			first, last = view(users=[ME, MATE, THIRD]), view(users=[ME, MATE, THIRD], page=9)
		self.assertEqual((self.users(first), first["pages"], first["total"]), ([ME, MATE], 2, 3))
		self.assertEqual((self.users(last), last["page"]), ([THIRD], 2))

	def test_groups_are_private_unless_shared(self):
		group = as_user(
			MATE,
			frappe.get_doc({"doctype": "Schedule Group", "group_name": "Team", "members": [{"user": u} for u in (THIRD, FOREIGN, THIRD)]}).insert,
		)
		self.assertEqual(len(group.members), 2)  # listed twice, kept once
		self.assertRaises(frappe.PermissionError, view, group=group.name)
		self.assertEqual(as_user(ME, api.get_options)["groups"], [])
		frappe.db.set_value("Schedule Group", group.name, "shared", 1)
		self.assertEqual(self.users(view(group=group.name)), [THIRD])  # a group does not open another company
		self.assertEqual([g.name for g in as_user(ME, api.get_options)["groups"]], [group.name])
		mine = frappe.get_doc("Schedule Group", group.name)
		self.assertRaises(frappe.PermissionError, as_user, ME, mine.save)
		self.assertRaises(frappe.PermissionError, as_user, ME, mine.delete)

	def test_options_and_search(self):
		o = as_user(ME, api.get_options)
		depth = {d["value"]: d["depth"] for d in o["departments"]}
		self.assertEqual(depth[self.section], depth[self.division] + 1)
		self.assertEqual(o["my_department"], self.section)
		empty = make_department("SC Empty")
		self.assertIn(empty, [d["value"] for d in as_user(ME, api.visible_departments)])
		self.assertNotIn(empty, depth)
		self.assertNotIn(empty, [d["value"] for d in as_user(ME, api.get_options)["departments"]])
		found = lambda txt: {r["value"] for r in as_user(ME, api.search_people, txt)}  # noqa: E731
		self.assertIn(MATE, found("sc-mate"))
		self.assertIn(MATE, found("SC Division"))
		self.assertEqual(found("sc-foreign"), set())
		self.assertEqual(found("%"), set())

	def test_only_desk_users(self):
		if not frappe.db.exists("User", WEBSITE):
			frappe.get_doc({"doctype": "User", "email": WEBSITE, "first_name": "W", "user_type": "Website User", "send_welcome_email": 0}).insert()
		for fn, kw in ((api.get_options, {}), (api.search_people, {}), (api.get_schedule, {"start": DAY}), (api.create_schedule, {"subject": "x", "start": DAY, "end": DAY, "all_day": 1})):
			self.assertRaises(frappe.PermissionError, as_user, WEBSITE, fn, **kw)

	# What is sent ---------------------------------------------------------------

	def test_hidden_titles_are_not_sent(self):
		add_event()
		data = view(users=[MATE])
		self.assertEqual(len(data["entries"]), 1)
		self.assertNotIn(SECRET, json.dumps(data, default=str))
		settings(schedule_visibility="Show Title")
		self.assertIn(SECRET, json.dumps(view(users=[MATE]), default=str))

	def test_cut_at_each_day(self):
		add_event(start="2027-02-02 22:00:00", end="2027-02-04 06:00:00")
		data = view(users=[MATE], days=7)
		self.assertEqual([(e["date"][-2:], e["start"], e["end"]) for e in data["entries"]], [("02", 1320, 1440), ("03", 0, 1440), ("04", 0, 360)])
		self.assertEqual((data["start"], data["end"], len(data["dates"])), (0, 1440, 7))
		self.assertEqual((view()["start"], view(start="2027-03-02")["end"]), (480, 1200))

	# Adding ---------------------------------------------------------------------

	def test_add_with_participants(self):
		r = create(participants=json.dumps([MATE, ME, MATE]), visibility="Show Title", description="<b>x</b>\nline")
		ev = frappe.get_doc("Event", r["name"])
		self.assertEqual((ev.owner, ev.event_type, ev.jw_visibility), (ME, "Private", "Show Title"))
		self.assertEqual([p.email for p in ev.event_participants], [MATE])
		self.assertIn("&lt;b&gt;x", ev.description)
		self.assertTrue(frappe.db.exists("DocShare", {"share_doctype": "Event", "share_name": ev.name, "user": MATE}))
		self.assertEqual(frappe.get_all("Notification Log", {"document_name": ev.name}, pluck="for_user"), [MATE])
		self.assertEqual({e["person"] for e in view(users=[ME, MATE])["entries"]}, {ME, MATE})
		# They take part, but only the owner changes it.
		self.assertFalse(frappe.has_permission("Event", "write", ev.name, user=MATE))

	def test_a_participant_is_invited_until_they_accept(self):
		ev = create(participants=[MATE])["name"]
		of = lambda person, user=MATE: [e for e in view(user, users=[ME, MATE])["entries"] if e["person"] == person]  # noqa: E731
		[mine], [theirs] = of(ME, ME), of(MATE)
		self.assertFalse(mine["tentative"])  # the one who made it
		self.assertTrue(theirs["tentative"])  # not accepted yet: on their row only as an invitation
		self.assertEqual(as_user(MATE, participants.respond, ev, "Yes"), "Yes")
		self.assertFalse(of(MATE)[0]["tentative"])
		as_user(MATE, participants.respond, ev, "Maybe")
		self.assertTrue(of(MATE)[0]["tentative"])
		# Declining takes it off their schedule and their calendar.
		as_user(MATE, participants.respond, ev, "No")
		self.assertEqual(of(MATE), [])
		self.assertFalse(frappe.db.exists("DocShare", {"share_doctype": "Event", "share_name": ev, "user": MATE}))
		as_user(MATE, participants.respond, ev, "Yes")  # changed their mind
		self.assertTrue(frappe.db.exists("DocShare", {"share_doctype": "Event", "share_name": ev, "user": MATE}))
		self.assertEqual(len(of(MATE)), 1)

	def test_no_one_answers_for_someone_else(self):
		ev = create(participants=[MATE])["name"]
		for user in (ME, THIRD):  # the owner, and someone not invited
			self.assertRaises(frappe.PermissionError, as_user, user, participants.respond, ev, "Yes")
		self.assertRaises(frappe.ValidationError, as_user, MATE, participants.respond, ev, "Sure")
		self.assertIn(frappe.db.get_value("Event Participants", {"parent": ev}, "attending"), (None, ""))

	def test_all_day(self):
		create(start=DAY, end="2027-02-03", all_day=1)
		self.assertEqual([(e["date"][-2:], e["all_day"]) for e in view(users=[ME], days=7)["entries"]], [("02", True), ("03", True)])
		create(start="2027-03-01", end="2027-03-01", all_day=1)
		self.assertEqual(len(view(users=[ME], start="2027-03-01", days=7)["entries"]), 1)

	def test_refusals(self):
		for kw in ({"subject": " "}, {"end": f"{DAY} 10:00:00"}, {"end": f"{DAY} 09:00:00"}, {"participants": "{}x"}, {"participants": [1]}):
			self.assertRaises(Exception, create, **kw)
		self.assertRaises(frappe.PermissionError, create, participants=[FOREIGN])
		self.assertEqual(frappe.db.count("Event", {"owner": ME}), 0)

	def test_with_a_facility_there_is_one_event(self):
		make_facility("SC Api Room")
		r = create(facility="SC Api Room", participants=[MATE], visibility="Show Title", show_as_free=1)
		self.assertEqual((r["doctype"], r["status"]), ("Facility Booking", "Approved"))
		[ev] = frappe.get_all("Event", {"owner": ME}, ["name", "jw_visibility", "jw_show_as_free"])
		self.assertEqual((ev.jw_visibility, ev.jw_show_as_free), ("Show Title", 1))
		self.assertEqual(sorted(e["person"] for e in view(users=[ME, MATE])["entries"]), sorted([ME, MATE]))
		self.assertEqual(frappe.get_all("Notification Log", {"document_name": r["name"]}, pluck="for_user"), [MATE])
		# The choice follows the booking when it moves or repeats.
		moved = as_user(ME, reschedule, r["name"], f"{DAY} 13:00:00", f"{DAY} 14:00:00")
		as_user(ME, create_repeats, moved, "Weekly", count=1)
		self.assertEqual(frappe.get_all("Event", {"owner": ME}, pluck="jw_visibility"), ["Show Title"] * 2)

	def test_a_taken_facility_makes_nothing(self):
		make_facility("SC Api Room")
		create(MATE, facility="SC Api Room")
		frappe.db.savepoint("sc")
		self.assertRaises(frappe.ValidationError, create, facility="SC Api Room", participants=[MATE])
		frappe.db.rollback(save_point="sc")
		self.assertEqual(frappe.db.count("Event", {"owner": ME}), 0)
		self.assertEqual(frappe.db.count("Notification Log", {"for_user": MATE}), 0)
		self.assertRaises(frappe.ValidationError, create, facility="SC Api Room", all_day=1, start="2027-03-01", end="2027-03-01")

	def test_facility_waiting_for_approval(self):
		make_facility("SC Api Room", requires_approval=1, approver=ADMIN)
		self.assertEqual(create(facility="SC Api Room")["status"], "Pending Approval")
		[e] = view(MATE, users=[ME])["entries"]
		self.assertEqual((e["label"], e["tentative"]), ("SC Api Room", True))
