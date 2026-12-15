# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""自動承認 (Skip Repeated Approvers) and 引き上げ承認 (Allow Approving Ahead), options of the ringi type."""

import frappe
from frappe.tests import IntegrationTestCase

from japan_workplace.ringi.doctype.ringi.ringi import apply, approve, build_route, send_back
from japan_workplace.ringi.doctype.ringi.test_ringi import (
	ACC1,
	ACC2,
	ACC_ROLE,
	APPLICANT,
	DIRECTOR,
	MANAGER,
	as_user,
	make_template,
	open_todos,
	setup_fixtures,
	status_of,
)

IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "Employee", "User", "Role", "Department", "Currency", "DocType", "Ringi Type", "Ringi Route Template"]


def make_type(name, **options):
	if frappe.db.exists("Ringi Type", name):
		frappe.delete_doc("Ringi Type", name, force=True)
	return frappe.get_doc({"doctype": "Ringi Type", "type_name": name, **options}).insert()


def applied(ringi_type):
	def make():
		r = frappe.get_doc(
			{"doctype": "Ringi", "title": "Buy a car", "ringi_type": ringi_type, "amount": 100_000, "description": "<p>A van.</p>"}
		).insert()
		build_route(r.name)
		apply(r.name)
		return r.name

	return as_user(APPLICANT, make)


def steps(name):
	return [(s.step_no, s.approver, s.status) for s in frappe.get_doc("Ringi", name).steps]


class TestRingiSkip(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_fixtures()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def route(self, ringi_type, rows):
		make_template(f"{ringi_type} Route", rows, ringi_type=ringi_type, priority=9)

	# 自動承認 ---------------------------------------------------------------------

	def repeat_route(self, ringi_type):
		self.route(
			ringi_type,
			[
				{"step_no": 1, "step_type": "Approval", "approver_source": "User", "user": MANAGER},
				{"step_no": 2, "step_type": "Approval", "approver_source": "User", "user": DIRECTOR},
				{"step_no": 3, "step_type": "Decision", "approver_source": "User", "user": MANAGER},
			],
		)

	def test_repeated_approver_is_approved_automatically(self):
		make_type("RG Skip Repeat", auto_approve_repeat=1)
		self.repeat_route("RG Skip Repeat")
		name = applied("RG Skip Repeat")
		as_user(MANAGER, approve, name)
		as_user(DIRECTOR, approve, name)
		self.assertEqual(status_of(name), "Decided")
		r = frappe.get_doc("Ringi", name)
		self.assertEqual(r.steps[2].status, "Approved")
		self.assertFalse(r.steps[2].acted_by)  # nobody acted: the record says so
		self.assertIn("1", r.steps[2].note)
		self.assertEqual(open_todos(name), set())

	def test_without_the_option_the_approver_is_asked_again(self):
		make_type("RG Skip Off")
		self.repeat_route("RG Skip Off")
		name = applied("RG Skip Off")
		as_user(MANAGER, approve, name)
		as_user(DIRECTOR, approve, name)
		self.assertEqual(status_of(name), "In Approval")
		self.assertEqual(open_todos(name), {MANAGER})

	# 引き上げ承認 -------------------------------------------------------------------

	def ahead_route(self, ringi_type):
		self.route(
			ringi_type,
			[
				{"step_no": 1, "step_type": "Approval", "approver_source": "User", "user": MANAGER},
				{"step_no": 2, "step_type": "Consultation", "approver_source": "Role", "role": ACC_ROLE, "group_rule": "All"},
				{"step_no": 3, "step_type": "Decision", "approver_source": "User", "user": DIRECTOR},
			],
		)

	def test_the_decider_approves_ahead(self):
		make_type("RG Ahead", allow_pull_up=1)
		self.ahead_route("RG Ahead")
		name = applied("RG Ahead")
		self.assertTrue(frappe.get_doc("Ringi", name).ahead_rows_of(DIRECTOR))
		as_user(DIRECTOR, approve, name, "Go ahead")
		self.assertEqual(status_of(name), "Decided")
		self.assertEqual(
			steps(name),
			[(1, MANAGER, "Skipped"), (2, ACC1, "Skipped"), (2, ACC2, "Skipped"), (3, DIRECTOR, "Approved")],
		)
		r = frappe.get_doc("Ringi", name)
		self.assertIn("3", r.steps[0].note)
		self.assertEqual(r.steps[3].comment, "Go ahead")
		self.assertEqual(open_todos(name), set())

	def test_approving_ahead_inside_a_group_waits_for_the_rest(self):
		make_type("RG Ahead Group", allow_pull_up=1)
		self.ahead_route("RG Ahead Group")
		name = applied("RG Ahead Group")
		as_user(ACC1, approve, name)  # accounting approves while the manager has not
		self.assertEqual(
			steps(name),
			[(1, MANAGER, "Skipped"), (2, ACC1, "Approved"), (2, ACC2, "Pending"), (3, DIRECTOR, "Waiting")],
		)
		self.assertEqual(open_todos(name), {ACC2})
		as_user(ACC2, approve, name)
		self.assertEqual(open_todos(name), {DIRECTOR})

	def test_approving_ahead_needs_the_option_and_is_approval_only(self):
		make_type("RG Ahead Off")
		self.ahead_route("RG Ahead Off")
		name = applied("RG Ahead Off")
		with self.assertRaises(frappe.PermissionError):
			as_user(DIRECTOR, approve, name)
		make_type("RG Ahead On", allow_pull_up=1)
		self.ahead_route("RG Ahead On")
		name = applied("RG Ahead On")
		with self.assertRaises(frappe.PermissionError):
			as_user(DIRECTOR, send_back, name, "No")  # sending back is for the step whose turn it is
		self.assertEqual(status_of(name), "In Approval")

	def test_both_options_together(self):
		# The manager approves ahead of nobody (their turn); the director approves ahead of accounting;
		# the manager's second step is then approved automatically.
		make_type("RG Both", allow_pull_up=1, auto_approve_repeat=1)
		self.route(
			"RG Both",
			[
				{"step_no": 1, "step_type": "Approval", "approver_source": "User", "user": MANAGER},
				{"step_no": 2, "step_type": "Consultation", "approver_source": "Role", "role": ACC_ROLE, "group_rule": "Any"},
				{"step_no": 3, "step_type": "Approval", "approver_source": "User", "user": DIRECTOR},
				{"step_no": 4, "step_type": "Decision", "approver_source": "User", "user": MANAGER},
			],
		)
		name = applied("RG Both")
		as_user(MANAGER, approve, name)
		as_user(DIRECTOR, approve, name)
		self.assertEqual(status_of(name), "Decided")
		self.assertEqual([s for _, _, s in steps(name)], ["Approved", "Skipped", "Skipped", "Approved", "Approved"])
