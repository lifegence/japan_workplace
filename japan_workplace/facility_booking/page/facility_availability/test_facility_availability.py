# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from japan_workplace.facility_booking.doctype.facility_booking.test_facility_booking import (
	BOOKER,
	OTHER,
	make_booking,
	make_facility,
	make_user,
)
from japan_workplace.facility_booking.page.facility_availability.facility_availability import get_availability

DAY = "2030-02-04"


class TestFacilityAvailability(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for email in (BOOKER, OTHER):
			make_user(email, ["Desk User"])
		cls.room = make_facility("GW Avail Room", facility_type="Meeting Room", location="5F").name
		cls.car = make_facility(
			"GW Avail Car", facility_type="Vehicle", available_from="07:00:00", available_to="21:30:00"
		).name
		cls.off = make_facility("GW Avail Disabled", facility_type="Meeting Room", disabled=1).name
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def ours(self, data):
		return {f["name"] for f in data["facilities"] if f["name"].startswith("GW Avail")}

	def test_facilities_and_filters(self):
		data = get_availability(DAY)
		self.assertEqual(self.ours(data), {self.room, self.car})  # disabled is left out
		self.assertEqual(self.ours(get_availability(DAY, facility_type="Vehicle")), {self.car})
		self.assertEqual(self.ours(get_availability(DAY, location="5F")), {self.room})

	def test_grid_hours_follow_facility_hours(self):
		data = get_availability(DAY, facility_type="Vehicle")
		self.assertEqual(data["start"], 7 * 60)
		self.assertEqual(data["end"], 22 * 60)  # 21:30 is rounded up to the hour
		car = next(f for f in data["facilities"] if f["name"] == self.car)
		self.assertEqual((car["open_from"], car["open_to"]), (7 * 60, 21 * 60 + 30))
		self.assertEqual((car["available_from"], car["available_to"]), ("07:00", "21:30"))

	def test_only_holding_bookings_of_the_day(self):
		make_booking(self.room, f"{DAY} 10:00:00", f"{DAY} 11:30:00", title="Kept")
		make_booking(self.room, f"{DAY} 13:00:00", f"{DAY} 14:00:00", title="Draft", submit=False)
		cancelled = make_booking(self.room, f"{DAY} 15:00:00", f"{DAY} 16:00:00", title="Cancelled")
		frappe.set_user(BOOKER)
		cancelled.reload().cancel()
		frappe.set_user("Administrator")
		make_booking(self.room, "2030-02-05 10:00:00", "2030-02-05 11:00:00", title="Next day")

		titles = [b["title"] for b in get_availability(DAY)["bookings"] if b["facility"] == self.room]
		self.assertEqual(titles, ["Kept"])
		b = next(b for b in get_availability(DAY)["bookings"] if b["title"] == "Kept")
		self.assertEqual((b["start"], b["end"], b["status"]), (600, 690, "Approved"))

	def test_overnight_booking_is_clipped_and_widens_the_grid(self):
		make_booking(self.room, f"{DAY} 22:00:00", "2030-02-05 09:00:00", title="Overnight")
		today = get_availability(DAY, location="5F")
		b = next(b for b in today["bookings"] if b["title"] == "Overnight")
		self.assertEqual((b["start"], b["end"]), (22 * 60, 24 * 60))
		self.assertEqual(today["end"], 24 * 60)
		tomorrow = get_availability("2030-02-05", location="5F")
		b = next(b for b in tomorrow["bookings"] if b["title"] == "Overnight")
		self.assertEqual((b["start"], b["end"]), (0, 9 * 60))
		self.assertEqual(tomorrow["start"], 0)

	def test_other_users_see_bookings_and_whose_they_are(self):
		make_booking(self.room, f"{DAY} 09:00:00", f"{DAY} 10:00:00", title="Mine")
		frappe.set_user(OTHER)
		b = next(b for b in get_availability(DAY)["bookings"] if b["title"] == "Mine")
		self.assertFalse(b["is_mine"])
		self.assertEqual(b["booked_by"], BOOKER)
		frappe.set_user(BOOKER)
		b = next(b for b in get_availability(DAY)["bookings"] if b["title"] == "Mine")
		self.assertTrue(b["is_mine"])
