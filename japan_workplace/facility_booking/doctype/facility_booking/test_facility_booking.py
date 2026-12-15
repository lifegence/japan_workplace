# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import (
	approve_booking,
	get_events,
	reject_booking,
)

IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "Employee", "User", "Event", "Role", "Department", "Ringi Type"]

BOOKER = "gw-booker@example.com"
OTHER = "gw-other@example.com"
APPROVER = "gw-approver@example.com"
ATTENDEE = "gw-attendee@example.com"


def make_user(email, roles=()):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	user = frappe.get_doc("User", email)
	user.add_roles(*roles)
	return email


def make_facility(name, **kw):
	if frappe.db.exists("Facility", name):
		for b in frappe.get_all("Facility Booking", {"facility": name}, pluck="name"):
			frappe.db.delete("Facility Booking Attendee", {"parent": b})
			frappe.db.delete("Facility Booking", b)
		frappe.delete_doc("Facility", name, force=True)
	return frappe.get_doc({"doctype": "Facility", "facility_name": name, **kw}).insert()


def make_booking(facility, start, end, user=BOOKER, submit=True, **kw):
	frappe.set_user(user)
	try:
		doc = frappe.get_doc(
			{
				"doctype": "Facility Booking",
				"facility": facility,
				"title": kw.pop("title", "Weekly meeting"),
				"from_datetime": start,
				"to_datetime": end,
				**kw,
			}
		).insert()
		if submit:
			doc.submit()
		return doc
	finally:
		frappe.set_user("Administrator")


class TestFacilityBooking(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		for email in (BOOKER, OTHER, ATTENDEE):
			make_user(email, ["Desk User"])
		make_user(APPROVER, ["Desk User"])
		cls.room = make_facility("GW Test Room A", location="3F", capacity=8).name
		cls.approval_room = make_facility(
			"GW Test Board Room", requires_approval=1, approver=APPROVER, location="12F"
		).name
		# Keep the fixtures across the per-test rollbacks below.
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	# Overlap ------------------------------------------------------------------

	def test_overlap_is_rejected(self):
		make_booking(self.room, "2030-01-10 10:00:00", "2030-01-10 11:00:00")
		with self.assertRaises(frappe.ValidationError):
			make_booking(self.room, "2030-01-10 10:30:00", "2030-01-10 11:30:00", user=OTHER)

	def test_adjacent_slots_are_allowed(self):
		make_booking(self.room, "2030-01-11 10:00:00", "2030-01-11 11:00:00")
		b = make_booking(self.room, "2030-01-11 11:00:00", "2030-01-11 12:00:00", user=OTHER)
		self.assertEqual(b.status, "Approved")

	def test_cancelled_booking_frees_the_slot(self):
		b = make_booking(self.room, "2030-01-12 10:00:00", "2030-01-12 11:00:00")
		frappe.set_user(BOOKER)
		b.reload()
		b.cancel()
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Facility Booking", b.name, "status"), "Cancelled")
		make_booking(self.room, "2030-01-12 10:00:00", "2030-01-12 11:00:00", user=OTHER)

	def test_drafts_do_not_hold_the_slot(self):
		make_booking(self.room, "2030-01-13 10:00:00", "2030-01-13 11:00:00", submit=False)
		b = make_booking(self.room, "2030-01-13 10:00:00", "2030-01-13 11:00:00", user=OTHER)
		self.assertEqual(b.status, "Approved")
		# The draft can no longer be submitted.
		draft = frappe.get_all("Facility Booking", {"docstatus": 0, "facility": self.room}, pluck="name")[0]
		frappe.set_user(BOOKER)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc("Facility Booking", draft).submit()

	def test_end_before_start_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			make_booking(self.room, "2030-01-14 11:00:00", "2030-01-14 10:00:00")

	def test_rules_of_the_facility(self):
		limited = make_facility(
			"GW Test Limited Room", available_from="09:00:00", available_to="18:00:00", max_booking_hours=2
		).name
		with self.assertRaises(frappe.ValidationError):
			make_booking(limited, "2030-01-15 08:00:00", "2030-01-15 09:30:00")
		with self.assertRaises(frappe.ValidationError):
			make_booking(limited, "2030-01-15 10:00:00", "2030-01-15 13:00:00")
		make_booking(limited, "2030-01-15 10:00:00", "2030-01-15 12:00:00")

	# Approval -----------------------------------------------------------------

	def test_approval_flow(self):
		b = make_booking(self.approval_room, "2030-02-01 13:00:00", "2030-02-01 14:00:00", attendees=[{"user": ATTENDEE}])
		self.assertEqual(b.status, "Pending Approval")
		self.assertFalse(b.event)
		# The approver gets a ToDo.
		self.assertTrue(
			frappe.db.exists(
				"ToDo", {"reference_type": "Facility Booking", "reference_name": b.name, "allocated_to": APPROVER, "status": "Open"}
			)
		)
		# Pending bookings hold the slot.
		with self.assertRaises(frappe.ValidationError):
			make_booking(self.approval_room, "2030-02-01 13:30:00", "2030-02-01 14:30:00", user=OTHER)
		# The booker and other users cannot approve.
		for user in (BOOKER, OTHER):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError):
				approve_booking(b.name)
		frappe.set_user(APPROVER)
		approve_booking(b.name)
		frappe.set_user("Administrator")
		b.reload()
		self.assertEqual(b.status, "Approved")
		self.assertEqual(b.approved_by, APPROVER)
		self.assertTrue(b.event)
		self.assertFalse(
			frappe.db.exists("ToDo", {"reference_type": "Facility Booking", "reference_name": b.name, "status": "Open"})
		)

	def test_rejection_frees_the_slot(self):
		b = make_booking(self.approval_room, "2030-02-02 13:00:00", "2030-02-02 14:00:00")
		frappe.set_user(APPROVER)
		reject_booking(b.name, "Board meeting")
		frappe.set_user("Administrator")
		b.reload()
		self.assertEqual(b.status, "Rejected")
		self.assertEqual(b.rejection_reason, "Board meeting")
		self.assertFalse(b.event)
		with self.assertRaises(frappe.ValidationError):
			approve_booking(b.name)
		make_booking(self.approval_room, "2030-02-02 13:00:00", "2030-02-02 14:00:00", user=OTHER)

	# Calendar -----------------------------------------------------------------

	def test_event_is_created_for_booker_and_attendees(self):
		b = make_booking(self.room, "2030-03-01 15:00:00", "2030-03-01 16:30:00", attendees=[{"user": ATTENDEE}])
		event = frappe.get_doc("Event", b.event)
		self.assertEqual(event.owner, BOOKER)
		self.assertEqual(str(event.starts_on), "2030-03-01 15:00:00")
		self.assertEqual(str(event.ends_on), "2030-03-01 16:30:00")
		self.assertEqual(event.reference_doctype, "Facility Booking")
		self.assertEqual(event.reference_docname, b.name)
		self.assertEqual({p.email for p in event.event_participants}, {BOOKER, ATTENDEE})
		# The attendee sees it in their calendar; an unrelated user does not.
		self.assertTrue(frappe.has_permission("Event", doc=event, user=ATTENDEE))
		self.assertFalse(frappe.has_permission("Event", doc=event, user=OTHER))
		frappe.set_user(ATTENDEE)
		from frappe.desk.doctype.event.event import get_events as get_calendar_events

		self.assertIn(event.name, [e.name for e in get_calendar_events("2030-03-01", "2030-03-02")])
		frappe.set_user("Administrator")

	def test_cancel_removes_event(self):
		b = make_booking(self.room, "2030-03-02 15:00:00", "2030-03-02 16:00:00")
		event = b.event
		self.assertTrue(frappe.db.exists("Event", event))
		frappe.set_user(BOOKER)
		b.reload()
		b.cancel()
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists("Event", event))

	def test_calendar_feed(self):
		b = make_booking(self.room, "2030-03-03 09:00:00", "2030-03-03 10:00:00")
		rows = get_events("2030-03-03", "2030-03-04", filters=None)
		self.assertIn(b.name, [r.name for r in rows])
		self.assertEqual([r.color for r in rows if r.name == b.name], ["#2e7d32"])

	def test_others_can_read_but_not_edit(self):
		b = make_booking(self.room, "2030-03-04 09:00:00", "2030-03-04 10:00:00")
		self.assertTrue(frappe.has_permission("Facility Booking", "read", doc=b, user=OTHER))
		self.assertFalse(frappe.has_permission("Facility Booking", "cancel", doc=b, user=OTHER))
		self.assertTrue(frappe.has_permission("Facility Booking", "cancel", doc=b, user=BOOKER))
