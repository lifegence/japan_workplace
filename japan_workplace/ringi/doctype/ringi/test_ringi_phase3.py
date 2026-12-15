# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from japan_workplace.facility_booking.doctype.facility_booking.test_facility_booking import (
	BOOKER,
	make_booking,
	make_facility,
)
from japan_workplace.facility_booking.doctype.facility_booking.test_facility_booking import make_user as make_fb_user
from japan_workplace.ringi.doctype.ringi.ringi import apply, approve, send_back
from japan_workplace.ringi.doctype.ringi.test_ringi import (
	ACC1,
	APPLICANT,
	CONTRACT,
	DEPUTY,
	LEGAL,
	MANAGER,
	OUTSIDER,
	TYPE,
	as_user,
	delegate,
	new_ringi,
	setup_fixtures,
)
from japan_workplace.ringi.report.my_approval_tasks.my_approval_tasks import execute as my_tasks
from japan_workplace.ringi.report.ringi_authority_matrix.ringi_authority_matrix import execute as matrix
from japan_workplace.ringi.requirement import check_on_submit, rule_applies

IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "Employee", "User", "Role", "Department", "Currency", "DocType", "Ringi Type", "Ringi Route Template", "Facility", "Event"]


def decide(ringi):
	as_user(APPLICANT, apply, ringi.name)
	as_user(MANAGER, approve, ringi.name)
	for user in (ACC1, "rg-director@example.com"):
		try:
			as_user(user, approve, ringi.name)
		except frappe.PermissionError:
			pass
	assert frappe.db.get_value("Ringi", ringi.name, "status") == "Decided"


class TestRingiPhase3(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_fixtures()
		make_fb_user(BOOKER, ["Desk User"])
		cls.room = make_facility("RG Requirement Room").name
		frappe.db.delete("Ringi Requirement", {"document_type": "Facility Booking"})
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.cache.delete_value("ringi_requirements")

	def rule(self, **kw):
		return frappe.get_doc({"doctype": "Ringi Requirement", "document_type": "Facility Booking", **kw}).insert()

	# Requirement --------------------------------------------------------------

	def test_submit_needs_a_decided_ringi(self):
		self.rule(ringi_type=TYPE)
		booking = make_booking(self.room, "2030-03-01 10:00:00", "2030-03-01 11:00:00", submit=False)
		with self.assertRaises(frappe.ValidationError):
			as_user(BOOKER, booking.submit)
		other = new_ringi(300_000, ringi_type=CONTRACT, reference_doctype="Facility Booking", reference_name=booking.name)
		as_user(APPLICANT, apply, other.name)
		as_user(MANAGER, approve, other.name)  # a decided contract ringi does not count for a purchase rule
		with self.assertRaises(frappe.ValidationError):
			as_user(BOOKER, frappe.get_doc("Facility Booking", booking.name).submit)
		r = new_ringi(300_000, reference_doctype="Facility Booking", reference_name=booking.name)
		decide(r)
		doc = frappe.get_doc("Facility Booking", booking.name)
		as_user(BOOKER, doc.submit)
		self.assertEqual(frappe.db.get_value("Facility Booking", booking.name, "docstatus"), 1)

	def test_documents_without_a_rule_are_not_affected(self):
		booking = make_booking(self.room, "2030-03-02 10:00:00", "2030-03-02 11:00:00")
		self.assertEqual(booking.docstatus, 1)

	def test_amount_threshold(self):
		rule = frappe._dict(amount_field="grand_total", min_amount=1_000_000)
		self.assertFalse(rule_applies(rule, frappe._dict(grand_total=999_999)))
		self.assertTrue(rule_applies(rule, frappe._dict(grand_total=1_000_000)))
		self.assertTrue(rule_applies(frappe._dict(amount_field=None), frappe._dict()))

	def test_rule_validation(self):
		with self.assertRaises(frappe.ValidationError):
			self.rule(amount_field="no_such_field")
		with self.assertRaises(frappe.ValidationError):
			self.rule(amount_field="title")  # not an amount
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": "Ringi Requirement", "document_type": "Ringi Type"}).insert()

	def test_ringi_for_the_original_covers_the_amendment(self):
		self.rule()
		booking = make_booking(self.room, "2030-03-03 10:00:00", "2030-03-03 11:00:00", submit=False)
		decide(new_ringi(300_000, reference_doctype="Facility Booking", reference_name=booking.name))
		as_user(BOOKER, frappe.get_doc("Facility Booking", booking.name).submit)
		as_user(BOOKER, frappe.get_doc("Facility Booking", booking.name).cancel)
		amended = frappe.copy_doc(frappe.get_doc("Facility Booking", booking.name))
		amended.amended_from = booking.name
		amended.docstatus = 0
		as_user(BOOKER, amended.insert)
		check_on_submit(amended)  # does not raise

	# Notifications ------------------------------------------------------------

	def test_applicant_is_notified(self):
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		as_user(MANAGER, send_back, r.name, "Add the quotation")
		logs = frappe.get_all("Notification Log", filters={"for_user": APPLICANT, "document_name": r.name}, pluck="subject")
		self.assertEqual(len(logs), 1)
		self.assertIn("sent back", logs[0])

	def test_raven_messages_to_approvers_and_applicant(self):
		with patch("japan_workplace.notify.send_raven") as send:
			r = new_ringi(0, ringi_type=CONTRACT)
			as_user(APPLICANT, apply, r.name)
			as_user(MANAGER, approve, r.name)
		sent_to = [sorted(c.args[0]) for c in send.call_args_list]
		self.assertIn([MANAGER], sent_to)  # to approve
		self.assertIn([LEGAL], sent_to)  # circulation
		self.assertIn([APPLICANT], sent_to)  # decided

	# Reports ------------------------------------------------------------------

	def test_authority_matrix(self):
		columns, data = matrix({"ringi_type": TYPE})
		rows = {d["template"]: d for d in data}
		self.assertIn("RG Small", rows)
		self.assertIn("Superior", rows["RG Small"]["route"])
		self.assertIn("rg-ceo", rows["RG Large"]["decided_by"])
		_columns, data = matrix({"ringi_type": TYPE, "amount": 300_000})
		self.assertEqual([d["template"] for d in data if d["applies"]], ["RG Small"])

	def test_my_tasks(self):
		as_user(MANAGER, delegate, MANAGER, DEPUTY)
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		tasks = lambda u: {(d["document"], d["task"]) for d in as_user(u, my_tasks, {})[1]}  # noqa: E731
		self.assertIn((r.name, "To approve"), tasks(MANAGER))
		self.assertIn((r.name, "To approve (delegate)"), tasks(DEPUTY))
		self.assertIn((r.name, "My ringi"), tasks(APPLICANT))
		self.assertNotIn(r.name, {x[0] for x in tasks(OUTSIDER)})
		with self.assertRaises(frappe.PermissionError):
			as_user(OUTSIDER, my_tasks, {"user": MANAGER})
		c = new_ringi(0, ringi_type=CONTRACT)
		as_user(APPLICANT, apply, c.name)
		as_user(MANAGER, approve, c.name)
		self.assertIn((c.name, "To read (circulation)"), tasks(LEGAL))
