# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""The AI agent asks for the right on the DocType before it opens a document. What our skills submit must pass that
check for an ordinary user, while the rights on each document stay with its owner."""

import frappe
from frappe.tests import IntegrationTestCase

from japan_workplace.facility_booking.doctype.facility_booking.test_facility_booking import (
	BOOKER,
	OTHER,
	make_booking,
	make_facility,
	make_user,
)
from japan_workplace.ringi.doctype.ringi.test_ringi import as_user

OWNER_ONLY = ("write", "submit", "cancel", "delete", "amend", "email", "share")


class TestDocumentRights(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		for u in (BOOKER, OTHER):
			make_user(u, ["Desk User"])
		make_facility("JW Rights Room")

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_doctype_rights_the_agent_checks(self):
		for doctype in ("Facility Booking", "Approval Action", "Circulation"):
			for right in ("read", "create", "submit"):
				self.assertTrue(frappe.has_permission(doctype, right, user=BOOKER), (doctype, right))
		self.assertTrue(frappe.has_permission("Ringi", "create", user=BOOKER))

	def test_booking_rights_stay_with_the_owner(self):
		b = make_booking("JW Rights Room", "2027-03-01 10:00:00", "2027-03-01 11:00:00", submit=False)
		for right in OWNER_ONLY:
			self.assertTrue(frappe.has_permission("Facility Booking", right, b, user=BOOKER), right)
			self.assertFalse(frappe.has_permission("Facility Booking", right, b, user=OTHER), right)
		self.assertTrue(frappe.has_permission("Facility Booking", "read", b, user=OTHER))
		for action in ("submit", "delete", "save"):
			doc = frappe.get_doc("Facility Booking", b.name)
			self.assertRaises(frappe.PermissionError, as_user, OTHER, getattr(doc, action))
		as_user(BOOKER, frappe.get_doc("Facility Booking", b.name).submit)
		self.assertRaises(frappe.PermissionError, as_user, OTHER, frappe.get_doc("Facility Booking", b.name).cancel)

	def test_owner_cannot_be_forged(self):
		b = make_booking("JW Rights Room", "2027-03-02 10:00:00", "2027-03-02 11:00:00", submit=False)
		doc = frappe.get_doc("Facility Booking", b.name)
		doc.owner = OTHER
		self.assertRaises(Exception, as_user, OTHER, doc.save)
		self.assertEqual(frappe.db.get_value("Facility Booking", b.name, "owner"), BOOKER)

	def test_approval_actions_are_private(self):
		a = frappe.get_doc(
			{"doctype": "Approval Action", "reference_doctype": "Facility Booking", "reference_name": "x", "action": "Approve"}
		)
		a.name, a.owner = "JW-RIGHTS-AA", BOOKER
		a.db_insert()
		frappe.db.set_value("Approval Action", a.name, "owner", BOOKER)
		a = frappe.get_doc("Approval Action", a.name)
		for right in ("read", "write", "submit", "delete"):
			self.assertTrue(frappe.has_permission("Approval Action", right, a, user=BOOKER), right)
			self.assertFalse(frappe.has_permission("Approval Action", right, a, user=OTHER), right)
		names = lambda: frappe.get_list("Approval Action", pluck="name", limit=0)  # noqa: E731
		self.assertIn(a.name, as_user(BOOKER, names))
		self.assertNotIn(a.name, as_user(OTHER, names))

	def test_a_forged_sender_gets_nothing(self):
		"""Frappe checks the document as it was sent, so the rules must look at what is stored."""

		def circulation(submit):
			doc = frappe.get_doc({"doctype": "Circulation", "title": "t", "content": "<p>c</p>", "recipients": [{"user": OTHER}]}).insert()
			if submit:
				doc.submit()
			return doc.name

		draft, sent = as_user(BOOKER, circulation, False), as_user(BOOKER, circulation, True)
		for name, action in ((draft, "save"), (draft, "submit"), (sent, "cancel")):
			doc = frappe.get_doc("Circulation", name)
			doc.sender = OTHER
			self.assertRaises(frappe.PermissionError, as_user, OTHER, getattr(doc, action))
		mine = frappe.get_doc("Circulation", draft)
		mine.sender = OTHER  # nor can someone else be named as the sender
		as_user(BOOKER, mine.save)
		self.assertEqual(mine.sender, BOOKER)

		ringi = as_user(BOOKER, frappe.get_doc({"doctype": "Ringi", "title": "t", "content": "<p>c</p>"}).insert, ignore_mandatory=True)
		ringi.applicant = OTHER
		self.assertFalse(as_user(OTHER, ringi.has_permission, "write"))

		booking = make_booking("JW Rights Room", "2027-03-03 10:00:00", "2027-03-03 11:00:00", submit=True)
		booking.owner = OTHER
		self.assertRaises(frappe.PermissionError, as_user, OTHER, booking.cancel)

		group = as_user(BOOKER, frappe.get_doc({"doctype": "Schedule Group", "group_name": "jw rights", "members": [{"user": OTHER}]}).insert)
		group.update({"owner": OTHER, "shared": 1})
		for right in ("read", "write", "delete"):
			self.assertFalse(as_user(OTHER, group.has_permission, right))
		frappe.db.rollback()
