# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import (
	cancel_following,
	create_repeats,
	peak_quantity,
	reschedule,
)
from japan_workplace.facility_booking.doctype.facility_booking.test_facility_booking import (
	BOOKER,
	OTHER,
	make_booking,
	make_facility,
	make_user,
)
from japan_workplace.facility_booking.page.facility_availability.facility_availability import get_availability, get_week

IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "Employee", "User", "Event", "Role", "Department", "Ringi Type"]


def as_user(user, fn, *a, **kw):
	frappe.set_user(user)
	try:
		return fn(*a, **kw)
	finally:
		frappe.set_user("Administrator")


class TestBookingMore(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for u in (BOOKER, OTHER):
			make_user(u, ["Desk User"])
		cls.room = make_facility("GW More Room").name
		cls.projectors = make_facility("GW More Projector", facility_type="Equipment", quantity=3).name
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	# Quantity -------------------------------------------------------------------

	def test_items_with_quantity(self):
		make_booking(self.projectors, "2030-06-01 10:00:00", "2030-06-01 12:00:00", quantity=2)
		make_booking(self.projectors, "2030-06-01 11:00:00", "2030-06-01 13:00:00", user=OTHER)  # 3 of 3 at 11-12
		with self.assertRaises(frappe.ValidationError):
			make_booking(self.projectors, "2030-06-01 11:30:00", "2030-06-01 12:30:00")
		make_booking(self.projectors, "2030-06-01 12:00:00", "2030-06-01 13:00:00")  # 2 at 12-13: still one free
		with self.assertRaises(frappe.ValidationError):
			make_booking(self.projectors, "2030-06-02 10:00:00", "2030-06-02 11:00:00", quantity=4)  # more than exist
		with self.assertRaises(frappe.ValidationError):
			make_booking(self.room, "2030-06-01 10:30:00", "2030-06-01 11:00:00", quantity=2)

	def test_peak_quantity(self):
		b = lambda s, e, q=1: frappe._dict(from_datetime=f"2030-01-01 {s}:00", to_datetime=f"2030-01-01 {e}:00", quantity=q)  # noqa: E731
		self.assertEqual(peak_quantity([b("10:00", "11:00"), b("11:00", "12:00")], "2030-01-01 09:00:00", "2030-01-01 13:00:00"), 1)
		self.assertEqual(peak_quantity([b("10:00", "12:00", 2), b("11:00", "13:00")], "2030-01-01 09:00:00", "2030-01-01 13:00:00"), 3)

	def test_availability_shows_quantities(self):
		make_booking(self.projectors, "2030-06-03 10:00:00", "2030-06-03 11:00:00", quantity=2)
		data = get_availability("2030-06-03", facility=self.projectors)
		self.assertEqual(data["facilities"][0]["quantity"], 3)
		self.assertEqual(data["bookings"][0]["quantity"], 2)

	# Change ---------------------------------------------------------------------

	def test_reschedule(self):
		b = make_booking(self.room, "2030-06-04 10:00:00", "2030-06-04 11:00:00")
		new = as_user(BOOKER, reschedule, b.name, "2030-06-04 14:00:00", "2030-06-04 15:00:00")
		self.assertEqual(frappe.db.get_value("Facility Booking", b.name, "docstatus"), 2)
		n = frappe.get_doc("Facility Booking", new)
		self.assertEqual((str(n.from_datetime), n.amended_from, n.status, n.docstatus), ("2030-06-04 14:00:00", b.name, "Approved", 1))
		self.assertTrue(n.event)
		with self.assertRaises(frappe.PermissionError):
			as_user(OTHER, reschedule, new, "2030-06-04 16:00:00", "2030-06-04 17:00:00")

	def test_reschedule_into_a_taken_slot_keeps_the_original(self):
		b = make_booking(self.room, "2030-06-05 10:00:00", "2030-06-05 11:00:00")
		make_booking(self.room, "2030-06-05 14:00:00", "2030-06-05 15:00:00", user=OTHER)
		frappe.db.savepoint("fb_before_change")
		with self.assertRaises(frappe.ValidationError):
			as_user(BOOKER, reschedule, b.name, "2030-06-05 14:30:00", "2030-06-05 15:30:00")
		frappe.db.rollback(save_point="fb_before_change")  # what the failed request does
		self.assertEqual(frappe.db.get_value("Facility Booking", b.name, "docstatus"), 1)

	# Repeat ---------------------------------------------------------------------

	def test_weekly_repeats_skip_taken_slots(self):
		make_booking(self.room, "2030-07-15 10:00:00", "2030-07-15 11:00:00", user=OTHER)  # third Monday is taken
		first = make_booking(self.room, "2030-07-01 10:00:00", "2030-07-01 11:00:00", title="Weekly meeting")
		result = as_user(BOOKER, create_repeats, first.name, "Weekly", count=3)
		self.assertEqual(len(result["created"]), 2)
		self.assertEqual([s["from_datetime"][:10] for s in result["skipped"]], ["2030-07-15"])
		dates = sorted(str(frappe.db.get_value("Facility Booking", n, "from_datetime"))[:10] for n in result["created"])
		self.assertEqual(dates, ["2030-07-08", "2030-07-22"])
		self.assertEqual({frappe.db.get_value("Facility Booking", n, "repeat_of") for n in result["created"]}, {first.name})
		# cancel from the second one on: the first stays
		second = min(result["created"], key=lambda n: frappe.db.get_value("Facility Booking", n, "from_datetime"))
		cancelled = as_user(BOOKER, cancel_following, second)
		self.assertEqual(len(cancelled), 2)
		self.assertEqual(frappe.db.get_value("Facility Booking", first.name, "docstatus"), 1)

	def test_repeat_until_date(self):
		first = make_booking(self.room, "2030-08-01 09:00:00", "2030-08-01 09:30:00")
		result = as_user(BOOKER, create_repeats, first.name, "Daily", until="2030-08-04")
		self.assertEqual(len(result["created"]), 3)

	# Week view ------------------------------------------------------------------

	def test_week(self):
		make_booking(self.room, "2030-09-03 10:00:00", "2030-09-03 11:00:00", title="Tuesday")
		week = get_week(self.room, "2030-09-02")
		self.assertEqual(len(week["days"]), 7)
		self.assertEqual([b["title"] for b in week["days"][1]["bookings"]], ["Tuesday"])
		self.assertEqual(week["facility"]["name"], self.room)
