# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import json
import unittest
from unittest.mock import patch

import frappe
from frappe.desk.query_report import run as run_report
from frappe.tests import IntegrationTestCase

from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import reschedule
from japan_workplace.facility_booking.doctype.facility_booking.test_facility_booking import make_booking, make_facility
from japan_workplace.ringi.doctype.ringi.test_ringi import as_user, make_employee, make_user
from japan_workplace.schedule import api, free_time, sources
from japan_workplace.schedule.names import as_names, resolve_people
from japan_workplace.setup import set_new_settings
from japan_workplace.schedule.test_schedule import ADMIN, FOREIGN, HAS_HRMS, MATE, ME, PLACE, SECRET, THIRD, add_event, insert_raw, settings
from japan_workplace.schedule import test_schedule_api as base

DAY = "2027-02-02"  # a Tuesday
ROOMS = ("SC Find Small", "SC Find Large")


def at(hhmm, day=DAY):
	return f"{day} {hhmm}:00"


def find(user=ME, **kw):
	return as_user(user, api.find_time, **{"from_date": DAY, "to_date": DAY, "required": [MATE], **kw})


def starts(result):
	return [s["start"][11:16] for s in result["slots"]]


def report(name, user=ME, **filters):
	r = as_user(user, run_report, name, filters=filters)
	return r["result"], r["message"]


class TestFreeTime(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		base.make_people(cls)

	def setUp(self):
		base.clean()
		settings(work_start="09:00:00", work_end="18:00:00", lunch_start="12:00:00", lunch_end="13:00:00")
		for user, name in ((ME, "試験 太郎"), (MATE, "試験 花子"), (THIRD, "試験　次郎"), (FOREIGN, "他社 花子")):
			frappe.db.set_value("Employee", {"user_id": user}, "employee_name", name)

	def tearDown(self):
		frappe.set_user("Administrator")

	# Times ----------------------------------------------------------------------

	def test_working_hours_less_lunch(self):
		r = find(minutes=120)
		self.assertEqual(starts(r), ["09:00", "09:30", "10:00", "13:00", "13:30", "14:00", "14:30", "15:00", "15:30", "16:00"])
		self.assertEqual((r["almost"], r["more"], r["warnings"]), (False, False, []))
		self.assertIn("12:00", starts(find(minutes=120, skip_lunch=0)))
		self.assertEqual(starts(find(from_time="16:45", to_time="18:00")), ["17:00"])
		self.assertRaises(frappe.ValidationError, find, minutes=6 * 60)
		self.assertEqual(starts(find(minutes=8 * 60, skip_lunch=0)), ["09:00", "09:30", "10:00"])

	def test_everyone_required_is_free(self):
		add_event(ME, at("09:00"), at("11:00"))
		add_event(MATE, at("13:00"), at("17:00"))
		add_event(THIRD, at("17:00"), at("18:00"))
		# A meeting that ends when another starts does not clash.
		self.assertEqual(starts(find()), ["11:00", "17:00"])
		r = find(optional=[THIRD, MATE])
		self.assertEqual([s["optional_busy"] for s in r["slots"]], [[], ["試験　次郎"]])
		self.assertEqual([p["user"] for p in r["optional"]], [THIRD])  # required wins
		# The viewer counts, unless they say they need not be there.
		self.assertIn("09:00", starts(find(optional=[ME])))

	def test_what_is_not_busy(self):
		add_event(MATE, at("09:00"), at("18:00"), jw_show_as_free=1)
		self.assertEqual(len(find()["slots"]), 14)
		add_event(MATE, at("09:00"), at("18:00"))
		self.assertTrue(find()["almost"])

	def test_one_missing_when_there_is_no_time(self):
		add_event(MATE, at("09:00"), at("18:00"))
		add_event(ME, at("09:00"), at("17:00"))
		r = find()
		self.assertTrue(r["almost"])
		self.assertEqual([(s["start"][11:16], s["busy"]) for s in r["slots"]], [("17:00", ["試験 花子"])])
		text = json.dumps(r, ensure_ascii=False)
		self.assertNotIn(SECRET, text)
		self.assertNotIn(PLACE, text)

	def test_continue_after_the_last(self):
		r = find(minutes=30, to_date="2027-02-04")
		self.assertEqual((len(r["slots"]), r["more"]), (20, True))
		rest = find(minutes=30, to_date="2027-02-04", after=r["slots"][-1]["start"])
		self.assertGreater(rest["slots"][0]["start"], r["slots"][-1]["start"])
		total = [s["start"] for s in r["slots"] + rest["slots"]]
		self.assertEqual(total, sorted(set(total)))

	def test_days_off_and_the_past(self):
		# 2027-02-06 and 07 are a weekend, and these employees have no holiday list.
		with patch.object(api, "holiday_list_of", return_value=None):
			self.assertEqual(find(from_date="2027-02-06", to_date="2027-02-07")["slots"], [])
		with patch.object(api, "holiday_list_of", return_value="x"), patch.object(api, "holidays_of", return_value={DAY: "x"}):
			self.assertEqual(find()["slots"], [])
		now = frappe.utils.get_datetime(at("15:10"))
		with patch.object(free_time, "now_datetime", return_value=now), patch.object(free_time, "getdate", side_effect=lambda v=None: frappe.utils.getdate(v or DAY)):
			self.assertEqual(starts(find(from_date="2027-01-01")), ["15:30", "16:00", "16:30", "17:00"])

	def test_refusals(self):
		for kw in ({"minutes": 10}, {"minutes": 500}, {"to_date": "2027-02-01"}, {"to_date": "2027-02-16"}, {"from_time": "19:00"}, {"required": [f"x{i}@example.com" for i in range(20)]}):
			self.assertRaises(frappe.ValidationError, find, **kw)
		self.assertEqual(find(to_date="2027-02-15")["to_date"], "2027-02-15")
		# Someone whose schedule cannot be looked at must not come out as free.
		self.assertRaises(frappe.PermissionError, find, required=[FOREIGN])
		self.assertRaises(frappe.PermissionError, find, optional=[FOREIGN])
		if not frappe.db.exists("User", base.WEBSITE):
			frappe.get_doc({"doctype": "User", "email": base.WEBSITE, "first_name": "W", "user_type": "Website User", "send_welcome_email": 0}).insert()
		self.assertRaises(frappe.PermissionError, find, base.WEBSITE)

	def test_a_source_that_fails_is_said(self):
		def broken(*_a):
			raise RuntimeError

		with patch.object(sources, "SOURCES", (("Events", broken, None),)):
			self.assertEqual(len(find()["warnings"]), 1)
			self.assertIn("sc-mate", report("Free Time", required=MATE, from_date=DAY, to_date=DAY)[1])

	@unittest.skipUnless(HAS_HRMS, "hrms is not installed")
	def test_leave(self):
		leave = {"employee": make_employee(MATE), "docstatus": 1, "status": "Approved", "from_date": DAY, "to_date": DAY, "leave_type": "Sick Secret"}
		insert_raw("Leave Application", "SC-LEAVE", **leave, half_day=1, half_day_date=DAY)
		r = find()
		self.assertEqual(r["slots"][0]["half_day"], ["試験 花子"])
		self.assertNotIn("Sick", json.dumps(r, ensure_ascii=False))
		frappe.db.set_value("Leave Application", "SC-LEAVE", "half_day", 0)
		self.assertTrue(find()["almost"])

	# Facilities -----------------------------------------------------------------

	def rooms(self, **large):
		frappe.db.set_value("Facility", {"name": ("not in", ROOMS)}, "disabled", 1)
		make_facility(ROOMS[0], facility_type="Meeting Room", capacity=4)
		make_facility(ROOMS[1], facility_type="Meeting Room", capacity=12, **large)

	def test_facility(self):
		self.rooms(available_from="10:00:00", available_to="17:00:00", requires_approval=1, approver=ADMIN)
		make_booking(ROOMS[0], at("09:00"), at("16:30"), user=THIRD)
		r = find(facility_type="Meeting Room")
		self.assertEqual(starts(r)[0], "10:00")
		self.assertEqual(r["slots"][0]["facilities"], [{"name": ROOMS[1], "approval": True}])
		self.assertEqual(r["slots"][-1]["facilities"], [{"name": ROOMS[0], "approval": False}])  # 17:00
		self.assertEqual(starts(find(facility_type="Meeting Room", capacity=10))[-1], "16:00")
		none = find(facility_type="Vehicle")
		self.assertEqual((none["slots"], len(none["warnings"])), ([], 1))

	def test_every_time_offered_can_be_booked(self):
		self.rooms(quantity=2, max_booking_hours=1)
		for start, end in (("09:00", "10:30"), ("13:30", "15:00")):
			make_booking(ROOMS[0], at(start), at(end), user=THIRD)
		for _i in range(2):
			make_booking(ROOMS[1], at("10:00"), at("11:00"), user=THIRD)
		offered = {(s["start"], f["name"]) for s in find(facility_type="Meeting Room")["slots"] for f in s["facilities"]}
		for s in find()["slots"]:
			for room in ROOMS:
				frappe.db.savepoint("sc_try")
				try:
					as_user(ME, api.create_schedule, subject="x", start=s["start"], end=s["end"], facility=room)
					possible = True
				except frappe.ValidationError:
					possible = False
				frappe.db.rollback(save_point="sc_try")
				self.assertEqual((s["start"], room) in offered, possible, (s["start"], room))

	def test_restricted_facility_is_not_offered(self):
		self.rooms()
		for room in ROOMS:
			doc = frappe.get_doc("Facility", room)
			doc.update({"restrict_access": 1, "allowed_departments": [{"department": self.other}]})
			doc.save()
		frappe.local.jw_facility_access = None
		self.assertEqual(find(facility_type="Meeting Room")["slots"], [])
		self.assertTrue(find(THIRD, facility_type="Meeting Room")["slots"])

	# Names ----------------------------------------------------------------------

	def test_names(self):
		self.assertEqual(as_names("山田、 佐藤,鈴木\n佐藤"), ["山田", "佐藤", "鈴木"])
		self.assertEqual(as_names('["a", "b"]'), ["a", "b"])
		self.assertEqual(as_names(None), [])
		who = lambda v: as_user(ME, resolve_people, v)  # noqa: E731
		self.assertEqual(who("試験花子, 試験 次郎"), [MATE, THIRD])
		self.assertEqual(who([MATE.upper(), "花子"]), [MATE])  # the one in the other company is not found
		with self.assertRaises(frappe.ValidationError) as e:
			who("試験, 他社 花子")
		self.assertIn(MATE, str(e.exception))
		self.assertIn("他社 花子", str(e.exception))
		self.assertNotIn(FOREIGN, str(e.exception))
		self.assertRaises(frappe.ValidationError, who, "SC Division")  # a department is not a person

	# Reports --------------------------------------------------------------------

	def test_what_cannot_be_served_is_an_answer_not_an_error(self):
		for name, filters in (("Free Time", {"required": "試験"}), ("Schedule List", {"people": "試験"}), ("Schedule List", {"department": "SC なし"})):
			frappe.clear_messages()
			rows, message = report(name, from_date=DAY, to_date=DAY, **filters)
			self.assertEqual(rows, [])
			self.assertIn("SC Division" if "department" in filters else MATE, message)
			self.assertEqual(frappe.message_log, [])
		for name in ("Free Time", "Schedule List"):
			rows, message = report(name, from_date="2024-12-15", to_date="2024-12-15")  # a wrong year must be noticed
			self.assertEqual(rows, [])
			self.assertIn(frappe.utils.nowdate(), message)
		self.assertIn("past", message)

	def test_free_time_report(self):
		add_event(MATE, at("09:00"), at("17:00"))
		rows, message = report("Free Time", required="試験花子", from_date=DAY, to_date=DAY)
		self.assertEqual([str(r["start"])[11:16] for r in rows], ["17:00"])
		self.assertIn(MATE, message)  # the agent needs the user ID to add the participant
		self.assertNotIn(SECRET, json.dumps([rows, message], default=str))

	def test_schedule_list_report(self):
		add_event(MATE, at("09:00"), at("10:00"))
		add_event(ME, at("11:00"), at("12:00"), subject="Mine")
		get = lambda **kw: report("Schedule List", from_date=DAY, **kw)  # noqa: E731
		rows, message = get(department="SC Division")
		self.assertEqual([(r["full_name"], r["schedule"]) for r in rows], [("試験 太郎", "Mine"), ("試験 花子", "Busy")])
		self.assertEqual((rows[0]["document_type"], rows[1]["document"], rows[1]["location"]), ("Event", None, None))
		self.assertNotIn(SECRET, json.dumps([rows, message], default=str))
		rows, message = get(people="試験次郎")
		self.assertEqual(rows, [])
		self.assertIn("試験　次郎", message)
		self.assertEqual({r["full_name"] for r in get()[0]}, {"試験 太郎"})
		self.assertIn("14", get(to_date="2027-03-02")[1])

	# Participants of an event made elsewhere ------------------------------------

	def shared_with(self, name):
		return set(frappe.get_all("DocShare", {"share_doctype": "Event", "share_name": name}, pluck="user"))

	def told(self, name):
		return sorted(frappe.get_all("Notification Log", {"document_name": name}, pluck="for_user"))

	def test_event_made_by_the_agent_or_the_form(self):
		row = lambda u: {"reference_doctype": "User", "reference_docname": u}  # noqa: E731
		fields = {"doctype": "Event", "subject": "Plan", "event_type": "Private", "starts_on": at("10:00"), "ends_on": at("11:00")}
		make = lambda **kw: as_user(ME, lambda: frappe.get_doc({**fields, "event_participants": [row(MATE)], **kw}).insert())  # noqa: E731
		ev = make(jw_notify_participants=1)
		self.assertEqual((self.shared_with(ev.name), self.told(ev.name)), ({MATE}, [MATE]))
		# Without an e-mail in the row they are still found.
		self.assertNotIn("10:00", starts(find()))

		def change():
			doc = frappe.get_doc("Event", ev.name)
			doc.set("event_participants", [row(THIRD)])
			doc.save()
			doc.save()

		as_user(ME, change)
		self.assertEqual((self.shared_with(ev.name), self.told(ev.name)), ({THIRD}, sorted([MATE, THIRD])))
		plain = make()
		self.assertEqual((self.shared_with(plain.name), self.told(plain.name)), (set(), []))

	def test_booking_tells_the_attendees_once(self):
		self.rooms()
		b = make_booking(ROOMS[0], at("10:00"), at("11:00"), user=ME, attendees=[{"user": MATE}], notify_attendees=1)
		self.assertEqual(self.told(b.name), [MATE])
		moved = as_user(ME, reschedule, b.name, at("14:00"), at("15:00"))
		self.assertEqual(self.told(moved), [])

	def test_settings_added_by_an_update_get_their_default(self):
		one = lambda f: frappe.db.sql("select value from tabSingles where doctype='Japan Workplace Settings' and field=%s", f)  # noqa: E731
		settings(notify_via_raven=0, lunch_end=None)
		frappe.db.delete("Singles", {"doctype": "Japan Workplace Settings", "field": "lunch_start"})
		set_new_settings()
		self.assertEqual(one("lunch_start"), (("12:00:00",),))
		self.assertIn(one("lunch_end"), (((None,),), (("",),)))  # emptied on purpose
