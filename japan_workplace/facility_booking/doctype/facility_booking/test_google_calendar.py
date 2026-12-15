# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Approved bookings added to the booker's Google Calendar through Frappe's Google Calendar integration.

Google itself is replaced by a fake service: the test checks what Frappe would send and that a refusal does not
stop the approval. A real account is checked by hand (README).
"""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_to_date, get_datetime, nowdate

from japan_workplace.facility_booking.doctype.facility_booking.test_facility_booking import (
	ATTENDEE,
	BOOKER,
	make_booking,
	make_facility,
	make_user,
)

IGNORE_TEST_RECORD_DEPENDENCIES = [
	"Company",
	"Employee",
	"User",
	"Event",
	"Role",
	"Department",
	"Google Calendar",
	"Ringi Type",
]

ROOM = "GW Test Google Room"
GOOGLE = "frappe.integrations.doctype.google_calendar.google_calendar.get_google_calendar_object"


def fake_google(fail=False):
	service = MagicMock()
	insert = service.events.return_value.insert
	if fail:
		insert.return_value.execute.side_effect = RuntimeError("Google refused")
	else:
		insert.return_value.execute.return_value = {"id": "google-event-1"}
	account = frappe._dict(name="GW Test Calendar", push_to_google_calendar=1)
	return service, account


class TestGoogleCalendar(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_user(BOOKER, ["Desk User"])
		make_user(ATTENDEE, ["Desk User"])
		make_facility(ROOM)
		frappe.db.commit()

	def setUp(self):
		frappe.db.set_single_value("Google Settings", "enable", 1)
		frappe.db.set_single_value("Japan Workplace Settings", "sync_bookings_to_google", 1)
		if not frappe.db.exists("Google Calendar", "GW Test Calendar"):
			cal = frappe.get_doc(
				{
					"doctype": "Google Calendar",
					"calendar_name": "GW Test Calendar",
					"user": BOOKER,
					"enable": 1,
					"push_to_google_calendar": 1,
					"google_calendar_id": "booker@example.com",
				}
			)
			cal.name = "GW Test Calendar"
			cal.db_insert()  # no OAuth in the test

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_cache(doctype="Japan Workplace Settings")

	def book(self, day=5):
		start = get_datetime(add_days(nowdate(), day)).replace(hour=14)
		return make_booking(ROOM, start, add_to_date(start, hours=1), attendees=[{"user": ATTENDEE}])

	def test_approved_booking_is_pushed(self):
		service, account = fake_google()
		with patch(GOOGLE, return_value=(service, account)):
			b = self.book()
		event = frappe.get_doc("Event", frappe.db.get_value("Facility Booking", b.name, "event"))
		self.assertEqual(event.google_calendar, "GW Test Calendar")
		self.assertEqual(event.google_calendar_event_id, "google-event-1")
		kwargs = service.events.return_value.insert.call_args.kwargs
		self.assertEqual(kwargs["calendarId"], "booker@example.com")
		self.assertEqual(kwargs["body"]["summary"], event.subject)
		self.assertEqual(kwargs["body"]["attendees"], [{"email": ATTENDEE}])  # the booker owns the calendar

	def test_google_failure_does_not_stop_the_approval(self):
		service, account = fake_google(fail=True)
		errors = frappe.db.count("Error Log")
		with patch(GOOGLE, return_value=(service, account)):
			b = self.book(day=6)
		self.assertEqual(frappe.db.get_value("Facility Booking", b.name, "status"), "Approved")
		event = frappe.db.get_value("Facility Booking", b.name, "event")
		self.assertTrue(event)
		self.assertEqual(frappe.db.get_value("Event", event, "sync_with_google_calendar"), 0)
		self.assertEqual(frappe.db.count("Error Log"), errors + 1)

	def test_off_unless_enabled(self):
		frappe.db.set_single_value("Japan Workplace Settings", "sync_bookings_to_google", 0)
		frappe.clear_cache(doctype="Japan Workplace Settings")
		service, account = fake_google()
		with patch(GOOGLE, return_value=(service, account)):
			b = self.book(day=7)
		service.events.assert_not_called()
		event = frappe.db.get_value("Facility Booking", b.name, "event")
		self.assertEqual(frappe.db.get_value("Event", event, "sync_with_google_calendar"), 0)

	def test_cancel_goes_on_when_google_fails(self):
		service, account = fake_google()
		with patch(GOOGLE, return_value=(service, account)):
			b = self.book(day=8)
		event = frappe.db.get_value("Facility Booking", b.name, "event")
		with patch(GOOGLE, side_effect=RuntimeError("token expired")):
			frappe.set_user(BOOKER)
			frappe.get_doc("Facility Booking", b.name).cancel()
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Facility Booking", b.name, "status"), "Cancelled")
		self.assertFalse(frappe.db.exists("Event", event))
