# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import json
import unittest
from datetime import datetime
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from japan_workplace.facility_booking.doctype.facility_booking.test_facility_booking import make_booking, make_facility
from japan_workplace.ringi.doctype.ringi.test_ringi import as_user, make_employee, make_user
from japan_workplace.schedule import sources
from japan_workplace.schedule.visibility import schedule_of, visible_people

ME = "sc-me@example.com"
MATE = "sc-mate@example.com"
THIRD = "sc-third@example.com"
FOREIGN = "sc-foreign@example.com"  # another company
LEFT = "sc-left@example.com"  # no longer employed
ADMIN = "sc-admin@example.com"  # System Manager, same company
NOBODY = "sc-nobody@example.com"  # no employee record
SECRET = "Salary review of Sato"
PLACE = "Room Secret"
START, END = "2027-02-01 00:00:00", "2027-02-08 00:00:00"
HAS_HRMS = bool(frappe.db and frappe.db.exists("DocType", "Leave Application"))
HAS_MEET = bool(frappe.db and frappe.db.exists("DocType", "Internal Meeting"))


def settings(**kw):
	for k, v in kw.items():
		frappe.db.set_single_value("Japan Workplace Settings", k, v)
	frappe.clear_document_cache("Japan Workplace Settings", "Japan Workplace Settings")


def add_event(owner=MATE, start="2027-02-02 10:00:00", end="2027-02-02 11:00:00", people=(), **kw):
	def make():
		return frappe.get_doc(
			{
				"doctype": "Event", "subject": SECRET, "location": PLACE, "description": "Very private", "event_type": "Private",
				"starts_on": start, "ends_on": end, **kw,
				"event_participants": [
					{"reference_doctype": "User", "reference_docname": u, "email": u, "attending": a} for u, a in people
				],
			}
		).insert(ignore_permissions=True)  # fmt: skip

	return as_user(owner, make)


def look(viewer, users=(MATE,), start=START, end=END):
	entries, failed = as_user(viewer, schedule_of, list(users), start, end)
	assert not failed, failed
	return entries


def insert_raw(doctype, name, children=None, **values):
	doc = frappe.get_doc({"doctype": doctype, **values})
	doc.name = name
	doc.db_insert()
	for table, rows in (children or {}).items():
		for i, row in enumerate(rows):
			child = doc.append(table, row)
			child.name, child.idx = f"{name}-{i}", i + 1
			child.db_insert()
	return doc


class TestSchedule(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for u in (ME, MATE, THIRD, FOREIGN, LEFT, NOBODY):
			make_user(u)
		make_user(ADMIN, ["System Manager"])
		for u in (ME, MATE, THIRD, ADMIN):
			make_employee(u)
		frappe.db.set_value("Employee", make_employee(FOREIGN), "company", "SC Other Co")
		frappe.db.set_value("Employee", make_employee(LEFT), "status", "Left")

	def setUp(self):
		frappe.set_user("Administrator")
		# The test case rolls back after the class, not after each test.
		frappe.db.delete("Event", {"owner": ("like", "sc-%")})
		frappe.db.delete("Facility Booking", {"booked_by": ("like", "sc-%")})
		for doctype in ("Leave Application", "Attendance Request", "Internal Meeting"):
			if frappe.db.exists("DocType", doctype):
				frappe.db.delete(doctype, {"name": ("like", "SC-%")})
		settings(schedule_visibility="Busy Only", show_other_companies=0)

	def tearDown(self):
		frappe.set_user("Administrator")

	def assert_hidden(self, entries):
		self.assertTrue(entries)
		sent = json.dumps(entries, default=str)
		for word in (SECRET, PLACE, "Very private", "Event", "jw_"):
			self.assertNotIn(word, sent)
		for e in entries:
			self.assertFalse({"doctype", "name", "title", "location", "visibility"} & set(e))

	# Who sees what --------------------------------------------------------------

	def test_colleague_sees_only_busy(self):
		add_event()
		for viewer in (ME, ADMIN):
			[e] = look(viewer)
			self.assert_hidden([e])
			self.assertEqual((e.person, e.start, e.busy), (MATE, datetime(2027, 2, 2, 10), True))

	def test_owner_choice_and_default(self):
		ev = add_event(jw_visibility="Show Title")
		[e] = look(ME)
		self.assertEqual((e.label, e.location, e.get("name")), (SECRET, PLACE, None))
		frappe.db.set_value("Event", ev.name, "jw_visibility", "")
		self.assert_hidden(look(ME))
		settings(schedule_visibility="Show Title")
		self.assertEqual(look(ME)[0].label, SECRET)
		frappe.db.set_value("Event", ev.name, "jw_visibility", "Busy Only")
		self.assert_hidden(look(ME))

	def test_people_who_can_open_it(self):
		ev = add_event(people=[(THIRD, "")])
		for viewer in (MATE, THIRD):
			self.assertEqual((look(viewer)[0].label, look(viewer)[0].name), (SECRET, ev.name))
		self.assert_hidden(look(ME))
		frappe.share.add_docshare("Event", ev.name, ME, read=1, flags={"ignore_share_permission": True})
		self.assertEqual(look(ME)[0].name, ev.name)

	def test_public_event_is_open(self):
		add_event(event_type="Public")
		self.assertEqual(look(ME)[0].label, SECRET)

	def test_participant_who_can_open_matches_frappe(self):
		ev = add_event(people=[(THIRD, "")])
		for viewer, can in ((MATE, True), (THIRD, True), (ME, False)):
			self.assertEqual(frappe.has_permission("Event", "read", ev.name, user=viewer), can)
			self.assertEqual("name" in look(viewer)[0], can)

	def test_companies(self):
		everyone = [ME, MATE, FOREIGN, LEFT, NOBODY]
		self.assertEqual(visible_people(everyone, ME), [ME, MATE])
		self.assertEqual(visible_people(everyone, NOBODY), [NOBODY])
		add_event(owner=FOREIGN)
		self.assertEqual(look(ME, [FOREIGN]), [])
		settings(show_other_companies=1)
		self.assertEqual(visible_people(everyone, ME), [ME, MATE, FOREIGN])
		self.assertEqual(len(look(ME, [FOREIGN])), 1)

	# Events ---------------------------------------------------------------------

	def test_participants_and_answers(self):
		add_event(owner=MATE, people=[(ME, "Yes"), (THIRD, "No")])
		self.assertEqual({e.person for e in look(ME, [ME, MATE, THIRD])}, {ME, MATE})

	def test_owner_listed_as_participant_counts_once(self):
		add_event(owner=MATE, people=[(MATE, "Yes")])
		self.assertEqual(len(look(MATE)), 1)
		frappe.db.delete("Event", {"owner": MATE})
		add_event(owner=MATE, people=[(MATE, "No"), (ME, "Yes")])
		self.assertEqual({e.person for e in look(ME, [ME, MATE])}, {ME})

	def test_status_free_and_repeat(self):
		add_event(status="Cancelled")
		add_event(status="Closed")
		self.assertEqual(look(ME), [])
		add_event(jw_show_as_free=1)
		self.assertFalse(look(ME)[0].busy)
		frappe.db.delete("Event", {"owner": MATE})
		add_event(start="2027-01-04 10:00:00", end="2027-01-04 11:00:00", repeat_this_event=1, repeat_on="Weekly", monday=1, friday=1)
		self.assertEqual([e.start.day for e in look(ME)], [1, 5])

	def test_edges_of_the_period(self):
		add_event(start="2027-01-31 23:00:00", end="2027-02-01 01:00:00")
		add_event(start="2027-01-20 00:00:00", end="2027-02-20 00:00:00", all_day=1)
		add_event(start="2027-02-03 10:00:00", end=None)
		add_event(start="2027-01-31 00:00:00", end="2027-01-31 00:00:00", all_day=1)  # the day before
		add_event(start="2027-02-08 00:00:00", end="2027-02-08 01:00:00")  # the day after
		self.assertEqual(sorted(e.start.day for e in look(ME)), [3, 20, 31])

	# Other sources --------------------------------------------------------------

	def test_booking_waiting_for_approval(self):
		make_facility("SC Room", requires_approval=1, approver="Administrator")
		b = make_booking("SC Room", "2027-02-03 10:00:00", "2027-02-03 11:00:00", user=MATE, title=SECRET, attendees=[{"user": THIRD}])
		self.assertEqual(b.status, "Pending Approval")
		for e in look(ME, [MATE, THIRD]):
			self.assertEqual((e.label, e.tentative, e.busy, e.get("name")), ("SC Room", True, True, None))
		self.assertEqual((look(MATE)[0].label, look(MATE)[0].name), (SECRET, b.name))
		# A facility the viewer may not use is not named.
		frappe.db.set_value("Facility", "SC Room", {"restrict_access": 1, "company": "SC Other Co"})
		frappe.local.jw_facility_access = None
		[e] = look(ME)
		self.assertNotIn("SC Room", json.dumps(e, default=str))
		# Once approved it is there once, from its Event.
		frappe.db.set_value("Facility", "SC Room", "restrict_access", 0)
		frappe.get_doc("Facility Booking", b.name).approve()
		[e] = look(MATE)
		self.assertEqual((e.kind, e.tentative), ("event", False))

	@unittest.skipUnless(HAS_HRMS, "hrms is not installed")
	def test_leave_shows_neither_type_nor_reason(self):
		emp = make_employee(MATE)
		leave = {"employee": emp, "leave_type": "SC Maternity", "description": SECRET, "status": "Approved", "docstatus": 1, "company": "RG Test Co"}
		insert_raw("Leave Application", "SC-L1", from_date="2027-01-30", to_date="2027-02-02", **leave)
		insert_raw("Leave Application", "SC-L2", from_date="2027-02-04", to_date="2027-02-05", half_day=1, half_day_date="2027-02-05", **leave)
		insert_raw("Leave Application", "SC-L3", from_date="2027-02-06", to_date="2027-02-06", **{**leave, "docstatus": 0, "status": "Open"})
		for viewer in (ME, MATE, ADMIN):
			entries = look(viewer)
			self.assertEqual([(e.start.day, e.kind, e.busy) for e in entries], [(1, "leave", True), (2, "leave", True), (4, "leave", True), (5, "half_leave", False)])
			sent = json.dumps(entries, default=str)
			self.assertNotIn("Maternity", sent)
			self.assertNotIn(SECRET, sent)

	@unittest.skipUnless(HAS_HRMS, "hrms is not installed")
	def test_working_from_home_is_not_busy(self):
		insert_raw("Attendance Request", "SC-A1", employee=make_employee(MATE), from_date="2027-02-01", to_date="2027-02-01", reason="Work From Home", explanation=SECRET, docstatus=1, company="RG Test Co")
		[e] = look(ME)
		self.assertEqual((e.kind, e.busy), ("home", False))
		self.assertNotIn(SECRET, json.dumps(e, default=str))

	@unittest.skipUnless(HAS_MEET, "eventmeet is not installed")
	def test_internal_meetings(self):
		insert_raw(
			"Internal Meeting", "SC-M1", title=SECRET, status="Invited", organizer=MATE, location=PLACE,
			starts_at="2027-02-04 10:00:00", ends_at="2027-02-04 11:00:00",
			children={"attendees": [{"user": THIRD, "optional": 1}]},
		)  # fmt: skip
		insert_raw("Internal Meeting", "SC-M2", title="x", status="Cancelled", organizer=MATE, starts_at="2027-02-04 10:00:00", ends_at="2027-02-04 11:00:00")
		[mate, third] = look(ME, [MATE, THIRD])
		self.assert_hidden([mate, third])
		self.assertEqual((mate.busy, third.busy, third.tentative), (True, False, True))
		self.assertEqual(look(THIRD)[0].label, SECRET)

	def test_a_broken_source_is_reported(self):
		add_event()

		def broken(*_args):
			raise RuntimeError("boom")

		with patch.object(sources, "SOURCES", (*sources.SOURCES, ("Broken", broken, None), ("Absent", broken, "No Such DocType"))):
			entries, failed = as_user(ME, schedule_of, [MATE], START, END)
		self.assertEqual((len(entries), failed), (1, ["Broken"]))
