# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Facilities limited to some departments (施設の公開範囲)."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_to_date, get_datetime, nowdate

from japan_workplace.facility_booking.access import can_use, clear_cache
from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import get_events
from japan_workplace.facility_booking.page.facility_availability.facility_availability import get_availability
from japan_workplace.ringi.doctype.ringi import test_ringi_department as org
from japan_workplace.org import has_concurrent_posts
from japan_workplace.ringi.doctype.ringi.test_ringi import as_user

IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "Employee", "User", "Role", "Department", "Event", "Ringi Type"]

LAB, OPEN_ROOM = "DH Test Lab", "DH Test Open Room"


def make_facility(name, **kw):
	if frappe.db.exists("Facility", name):
		for b in frappe.get_all("Facility Booking", {"facility": name}, pluck="name"):
			frappe.db.delete("Facility Booking Attendee", {"parent": b})
			frappe.db.delete("Facility Booking", b)
		frappe.delete_doc("Facility", name, force=True)
	return frappe.get_doc({"doctype": "Facility", "facility_name": name, **kw}).insert()


def book(facility, user, day=3):
	start = get_datetime(add_days(nowdate(), day)).replace(hour=10)

	def make():
		doc = frappe.get_doc(
			{
				"doctype": "Facility Booking",
				"facility": facility,
				"title": "Experiment",
				"from_datetime": start,
				"to_datetime": add_to_date(start, hours=1),
			}
		).insert()
		doc.submit()
		return doc

	return as_user(user, make)


def visible_facilities(user):
	return set(as_user(user, frappe.get_list, "Facility", pluck="name"))


class TestFacilityAccess(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		org.setup_fixtures()
		frappe.db.set_value("Employee", {"user_id": org.MKT_HEAD}, "department", org.MKT)
		make_facility(LAB, restrict_access=1, allowed_departments=[{"department": org.SALES}])
		make_facility(OPEN_ROOM)
		frappe.db.commit()

	def setUp(self):
		clear_cache()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_cache(user=org.BOOKER)  # roles are cached outside the transaction
		clear_cache()

	def test_department_and_sub_departments_can_use(self):
		self.assertTrue(can_use(LAB, org.SECTION_HEAD))  # Sales
		self.assertTrue(can_use(LAB, org.STAFF))  # Sales 1, under Sales
		self.assertFalse(can_use(LAB, org.MKT_HEAD))  # Marketing
		self.assertFalse(can_use(LAB, org.BOOKER))  # no department

	def test_others_do_not_see_the_facility(self):
		self.assertIn(LAB, visible_facilities(org.STAFF))
		self.assertNotIn(LAB, visible_facilities(org.MKT_HEAD))
		self.assertIn(OPEN_ROOM, visible_facilities(org.MKT_HEAD))
		self.assertFalse(frappe.has_permission("Facility", "read", LAB, user=org.MKT_HEAD))
		self.assertTrue(frappe.has_permission("Facility", "read", OPEN_ROOM, user=org.MKT_HEAD))
		names = {
			f.name for f in as_user(org.MKT_HEAD, get_availability, add_days(nowdate(), 3))["facilities"]
		}
		self.assertNotIn(LAB, names)
		self.assertIn(OPEN_ROOM, names)

	def test_others_cannot_book(self):
		self.assertEqual(book(LAB, org.STAFF).status, "Approved")
		with self.assertRaises(frappe.PermissionError):
			book(LAB, org.MKT_HEAD, day=4)

	def test_bookings_of_the_facility_are_hidden_too(self):
		b = book(LAB, org.STAFF)
		self.assertFalse(frappe.has_permission("Facility Booking", "read", b.name, user=org.MKT_HEAD))
		self.assertNotIn(b.name, as_user(org.MKT_HEAD, frappe.get_list, "Facility Booking", pluck="name"))
		self.assertIn(b.name, as_user(org.SECTION_HEAD, frappe.get_list, "Facility Booking", pluck="name"))
		start, end = add_days(nowdate(), 2), add_days(nowdate(), 5)
		self.assertNotIn(b.name, [e.name for e in as_user(org.MKT_HEAD, get_events, start, end)])
		self.assertIn(b.name, [e.name for e in as_user(org.SECTION_HEAD, get_events, start, end)])

	def test_approver_and_manager_always_see_it(self):
		frappe.db.set_value("Facility", LAB, {"requires_approval": 1, "approver": org.MKT_HEAD})
		frappe.clear_document_cache("Facility", LAB)
		self.assertTrue(can_use(LAB, org.MKT_HEAD))
		frappe.get_doc("User", org.BOOKER).add_roles("Facility Manager")
		self.assertTrue(can_use(LAB, org.BOOKER))

	def test_company_when_no_department_is_listed(self):
		company = frappe.get_all("Company", pluck="name", order_by="creation asc", limit=1)[0]
		doc = frappe.get_doc("Facility", LAB)
		doc.company = company
		doc.allowed_departments = []
		doc.save()
		frappe.db.set_value("Employee", {"user_id": org.BOOKER}, "company", company)
		clear_cache()
		self.assertTrue(can_use(LAB, org.BOOKER))
		self.assertFalse(can_use(LAB, org.STAFF))  # another company

	def test_limit_needs_departments_or_company(self):
		with self.assertRaises(frappe.ValidationError):
			make_facility("DH Test Closed", restrict_access=1, company="")

	def test_concurrent_post_department(self):
		if not has_concurrent_posts():
			self.skipTest("japan_hr_compliance is not installed")
		org.make_post(org.MKT_HEAD, org.SALES)
		self.assertTrue(can_use(LAB, org.MKT_HEAD))
