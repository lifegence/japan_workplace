# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import approve_booking
from japan_workplace.facility_booking.doctype.facility_booking.test_facility_booking import (
	APPROVER,
	BOOKER,
	make_booking,
	make_facility,
)
from japan_workplace.facility_booking.doctype.facility_booking.test_facility_booking import make_user as make_fb_user
from japan_workplace.ringi.doctype.ringi.ringi import apply
from japan_workplace.ringi.doctype.ringi.test_ringi import (
	APPLICANT,
	DEPUTY,
	MANAGER,
	OUTSIDER,
	TYPE,
	as_user,
	delegate,
	new_ringi,
	setup_fixtures,
)
from japan_workplace.ringi.report.my_approval_tasks.my_approval_tasks import execute as my_tasks

IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "Employee", "User", "Role", "Department", "Currency", "DocType", "Ringi Type", "Ringi Route Template", "Facility", "Event", "Ringi", "Facility Booking"]


def todos(doctype, name):
	return set(frappe.get_all("ToDo", filters={"reference_type": doctype, "reference_name": name, "status": "Open"}, pluck="allocated_to"))


def action(user, doctype, name, act="Approve", comment=None, submit=True):
	def run():
		doc = frappe.get_doc(
			{"doctype": "Approval Action", "reference_doctype": doctype, "reference_name": name, "action": act, "comment": comment}
		).insert()
		if submit:
			doc.submit()
		return doc

	return as_user(user, run)


class TestApprovalAction(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_fixtures()
		for u in (BOOKER, APPROVER):
			make_fb_user(u, ["Desk User"])
		cls.room = make_facility("RG Approval Room", requires_approval=1, approver=APPROVER).name
		frappe.db.delete("Approval Delegation", {"user": APPROVER})
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	# Facility bookings with delegation (option C) ------------------------------

	def test_delegate_approves_a_facility_booking(self):
		as_user(APPROVER, delegate, APPROVER, DEPUTY)
		b = make_booking(self.room, "2030-04-01 10:00:00", "2030-04-01 11:00:00")
		self.assertEqual(todos("Facility Booking", b.name), {APPROVER, DEPUTY})
		as_user(DEPUTY, approve_booking, b.name)
		b.reload()
		self.assertEqual((b.status, b.approved_by, b.on_behalf), ("Approved", DEPUTY, 1))
		self.assertTrue(frappe.db.exists("Notification Log", {"for_user": BOOKER, "document_name": b.name}))

	def test_delegation_added_later_and_typed_delegations(self):
		b = make_booking(self.room, "2030-04-02 10:00:00", "2030-04-02 11:00:00")
		self.assertEqual(todos("Facility Booking", b.name), {APPROVER})
		as_user(APPROVER, delegate, APPROVER, OUTSIDER, ringi_type=TYPE)  # a ringi-only delegation
		self.assertEqual(todos("Facility Booking", b.name), {APPROVER})
		with self.assertRaises(frappe.PermissionError):
			as_user(OUTSIDER, approve_booking, b.name)
		as_user(APPROVER, delegate, APPROVER, DEPUTY)
		self.assertEqual(todos("Facility Booking", b.name), {APPROVER, DEPUTY})

	def test_my_approval_tasks_include_bookings(self):
		as_user(APPROVER, delegate, APPROVER, DEPUTY)
		b = make_booking(self.room, "2030-04-03 10:00:00", "2030-04-03 11:00:00")
		tasks = lambda u: {(d["document"], d["task"]) for d in as_user(u, my_tasks, {})[1]}  # noqa: E731
		self.assertIn((b.name, "To approve"), tasks(APPROVER))
		self.assertIn((b.name, "To approve (delegate)"), tasks(DEPUTY))
		self.assertEqual({x[1] for x in tasks(BOOKER) if x[0] == b.name}, {"My booking"})  # theirs, not to approve

	# Approval Action ----------------------------------------------------------

	def test_approve_a_ringi_by_action(self):
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		a = action(MANAGER, "Ringi", r.name, comment="OK from the agent")
		r.reload()
		self.assertEqual((r.steps[0].status, r.steps[0].acted_by, r.steps[0].comment), ("Approved", MANAGER, "OK from the agent"))
		self.assertEqual(a.document_title, r.title)
		self.assertTrue(frappe.db.get_value("Approval Action", a.name, "result"))

	def test_action_rules(self):
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		with self.assertRaises(frappe.PermissionError):
			action(OUTSIDER, "Ringi", r.name)  # not their turn: refused already as a draft
		with self.assertRaises(frappe.ValidationError):
			action(MANAGER, "Ringi", r.name, "Send Back")  # reason required
		action(MANAGER, "Ringi", r.name, "Send Back", "Add the quotation")
		self.assertEqual(frappe.db.get_value("Ringi", r.name, "status"), "Returned")

	def test_draft_is_rechecked_on_submit(self):
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		draft = action(MANAGER, "Ringi", r.name, submit=False)
		action(MANAGER, "Ringi", r.name)  # approved meanwhile (e.g. on the form)
		with self.assertRaises(frappe.PermissionError):
			as_user(MANAGER, frappe.get_doc("Approval Action", draft.name).submit)

	def test_facility_booking_by_action(self):
		b = make_booking(self.room, "2030-04-04 10:00:00", "2030-04-04 11:00:00")
		for act in ("Send Back", "Apply", "Confirm Read"):
			with self.assertRaises(frappe.ValidationError):
				action(APPROVER, "Facility Booking", b.name, act, "No")
		a = action(APPROVER, "Facility Booking", b.name)
		self.assertEqual(frappe.db.get_value("Facility Booking", b.name, "status"), "Approved")
		# No cancel: Desk users lack the permission, and before_cancel refuses it for everyone else.
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			as_user(APPROVER, frappe.get_doc("Approval Action", a.name).cancel)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc("Approval Action", a.name).cancel()

	def test_applicant_actions(self):
		r = new_ringi(300_000)
		with self.assertRaises(frappe.PermissionError):
			action(MANAGER, "Ringi", r.name, "Apply")  # only the applicant
		action(APPLICANT, "Ringi", r.name, "Apply")
		self.assertEqual(frappe.db.get_value("Ringi", r.name, "status"), "In Approval")
		with self.assertRaises(frappe.ValidationError):
			action(APPLICANT, "Ringi", r.name, "Apply")  # already applied
		action(APPLICANT, "Ringi", r.name, "Withdraw")
		self.assertEqual(frappe.db.get_value("Ringi", r.name, "status"), "Withdrawn")

	def test_confirm_read_by_action(self):
		from japan_workplace.ringi.doctype.ringi.test_ringi import CONTRACT, LEGAL

		r = new_ringi(0, ringi_type=CONTRACT)
		action(APPLICANT, "Ringi", r.name, "Apply")
		with self.assertRaises(frappe.PermissionError):
			action(LEGAL, "Ringi", r.name, "Confirm Read")  # not decided yet
		action(MANAGER, "Ringi", r.name)
		a = action(LEGAL, "Ringi", r.name, "Confirm Read")
		row = next(s for s in frappe.get_doc("Ringi", r.name).steps if s.approver == LEGAL)
		self.assertEqual(row.status, "Read")
		self.assertTrue(frappe.db.get_value("Approval Action", a.name, "result"))

	# Facility approved by ringi -------------------------------------------------

	def test_facility_approved_by_ringi(self):
		room = make_facility("RG Ringi Room", approval_by_ringi=1, ringi_type=TYPE).name
		b = make_booking(room, "2030-05-01 10:00:00", "2030-05-01 11:00:00")
		self.assertEqual(b.status, "Pending Approval")
		self.assertEqual(todos("Facility Booking", b.name), set())  # nobody approves by hand
		self.assertTrue(frappe.db.exists("Notification Log", {"for_user": BOOKER, "document_name": b.name}))
		with self.assertRaises(frappe.ValidationError):
			approve_booking(b.name)  # not even a manager: the ringi is the approval
		r = new_ringi(300_000, reference_doctype="Facility Booking", reference_name=b.name)
		action(APPLICANT, "Ringi", r.name, "Apply")
		self.assertEqual(frappe.db.get_value("Facility Booking", b.name, "status"), "Pending Approval")
		action(MANAGER, "Ringi", r.name)
		for user in ("rg-acc1@example.com", "rg-director@example.com"):
			action(user, "Ringi", r.name)
		self.assertEqual(frappe.db.get_value("Ringi", r.name, "status"), "Decided")
		b.reload()
		self.assertEqual(b.status, "Approved")
		self.assertTrue(b.event)

	def test_ringi_rejected_rejects_the_booking(self):
		room = make_facility("RG Ringi Room 2", approval_by_ringi=1).name
		b = make_booking(room, "2030-05-02 10:00:00", "2030-05-02 11:00:00")
		r = new_ringi(300_000, reference_doctype="Facility Booking", reference_name=b.name)
		action(APPLICANT, "Ringi", r.name, "Apply")
		action(MANAGER, "Ringi", r.name, "Reject", "Use the small room")
		self.assertEqual(frappe.db.get_value("Facility Booking", b.name, "status"), "Rejected")
