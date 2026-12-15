# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
import frappe.client
from frappe.tests import IntegrationTestCase

from frappe.utils import add_days, nowdate

from japan_workplace.org import superior_of
from japan_workplace.ringi.doctype.ringi.ringi import (
	add_circulation,
	apply,
	approve,
	build_route,
	confirm_read,
	find_template,
	reject,
	send_back,
	withdraw,
)
from japan_workplace.tests.helpers import in_english, make_role

IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "Employee", "User", "Role", "Department", "Currency", "DocType", "Ringi Type", "Ringi Route Template"]

APPLICANT = "rg-applicant@example.com"
MANAGER = "rg-manager@example.com"  # applicant's superior
DIRECTOR = "rg-director@example.com"  # manager's superior
ACC1 = "rg-acc1@example.com"
ACC2 = "rg-acc2@example.com"
LEGAL = "rg-legal@example.com"
CEO = "rg-ceo@example.com"
OUTSIDER = "rg-outsider@example.com"
DEPUTY = "rg-deputy@example.com"
CONTRACT = "RG Test Contract"
ACC_ROLE = "RG Test Accounting"
TYPE = "RG Test Purchase"


def make_user(email, roles=()):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	frappe.get_doc("User", email).add_roles("Desk User", *roles)
	in_english(email)
	return email


def ensure_test_company():
	"""The company the test employees belong to, inserted directly (no chart of accounts needed)."""
	if not frappe.db.exists("Company", "RG Test Co"):
		company = frappe.get_doc({"doctype": "Company", "company_name": "RG Test Co", "abbr": "RGT", "default_currency": "JPY"})
		company.name = "RG Test Co"
		company.db_insert()


def make_employee(user, reports_to=None):
	name = frappe.db.get_value("Employee", {"user_id": user})
	if not name:
		ensure_test_company()
		emp = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": user.split("@")[0],
				"gender": "Other",
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-04-01",
				"status": "Active",
				"user_id": user,
				"company": "RG Test Co",
			}
		)
		# Inserted directly: the test only needs user_id and reports_to, not a full HR setup (company, holidays).
		emp.name = "RG-" + user.split("@")[0]
		emp.employee_name = emp.first_name
		emp.db_insert()
		name = emp.name
	frappe.db.set_value("Employee", name, "reports_to", reports_to)
	return name


def make_template(name, steps, **kw):
	if frappe.db.exists("Ringi Route Template", name):
		frappe.delete_doc("Ringi Route Template", name, force=True)
	# An empty company, not a missing one: the default company of the site would be filled in.
	return frappe.get_doc({"doctype": "Ringi Route Template", "template_name": name, "steps": steps, "company": "", **kw}).insert()


def as_user(user, fn, *args, **kw):
	frappe.set_user(user)
	try:
		return fn(*args, **kw)
	finally:
		frappe.set_user("Administrator")


def new_ringi(amount, user=APPLICANT, **kw):
	def make():
		return frappe.get_doc(
			{"doctype": "Ringi", "title": kw.pop("title", "Buy laptops"), "ringi_type": TYPE, "amount": amount,
			 "description": "<p>Five laptops for the new team.</p>", **kw}
		).insert()

	return as_user(user, make)


def status_of(name):
	return frappe.db.get_value("Ringi", name, "status")


def open_todos(name):
	return set(
		frappe.get_all("ToDo", filters={"reference_type": "Ringi", "reference_name": name, "status": "Open"}, pluck="allocated_to")
	)


def setup_fixtures():
	make_role(ACC_ROLE, (ACC1, ACC2))
	for u in (APPLICANT, MANAGER, DIRECTOR, LEGAL, CEO, OUTSIDER, DEPUTY):
		make_user(u)
	for u in (ACC1, ACC2):
		make_user(u, [ACC_ROLE])
	director = make_employee(DIRECTOR)
	manager = make_employee(MANAGER, director)
	make_employee(APPLICANT, manager)
	for t in (TYPE, CONTRACT):
		if not frappe.db.exists("Ringi Type", t):
			frappe.get_doc({"doctype": "Ringi Type", "type_name": t}).insert()
	frappe.db.delete("Approval Delegation", {"user": ("like", "rg-%")})
	for t in frappe.get_all("Ringi Route Template", pluck="name"):
		frappe.db.set_value("Ringi Route Template", t, "disabled", 1)
	# Small purchases: superior, then accounting (any one), then the director decides.
	make_template(
		"RG Small",
		[
			{"step_no": 1, "step_type": "Approval", "approver_source": "Superior", "level": 1},
			{"step_no": 2, "step_type": "Consultation", "approver_source": "Role", "role": ACC_ROLE, "group_rule": "Any"},
			{"step_no": 3, "step_type": "Decision", "approver_source": "Superior", "level": 2},
		],
		ringi_type=TYPE,
		max_amount=1_000_000,
	)
	# Large purchases: superior, accounting and legal together (all), then the CEO decides.
	make_template(
		"RG Large",
		[
			{"step_no": 1, "step_type": "Approval", "approver_source": "Superior", "level": 1},
			{"step_no": 2, "step_type": "Consultation", "approver_source": "User", "user": ACC1, "group_rule": "All"},
			{"step_no": 2, "step_type": "Consultation", "approver_source": "User", "user": LEGAL, "group_rule": "All"},
			{"step_no": 3, "step_type": "Decision", "approver_source": "User", "user": CEO},
		],
		ringi_type=TYPE,
		min_amount=1_000_000.01,
	)
	# Contracts: the superior decides, then legal reads it (circulation).
	make_template(
		"RG Contract",
		[
			{"step_no": 1, "step_type": "Decision", "approver_source": "Superior", "level": 1},
			{"step_no": 2, "step_type": "Circulation", "approver_source": "User", "user": LEGAL},
		],
		ringi_type=CONTRACT,
	)
	frappe.db.commit()


class TestRingi(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_fixtures()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	# Route --------------------------------------------------------------------

	def test_template_is_chosen_by_amount(self):
		self.assertEqual(find_template(TYPE, None, 300_000).name, "RG Small")
		self.assertEqual(find_template(TYPE, None, 5_000_000).name, "RG Large")
		self.assertIsNone(find_template("No Such Type", None, 300_000))

	def test_superior_is_resolved_from_employee(self):
		self.assertEqual(superior_of(APPLICANT), MANAGER)
		self.assertEqual(superior_of(APPLICANT, 2), DIRECTOR)
		self.assertIsNone(superior_of(DIRECTOR))

	def test_build_route(self):
		r = new_ringi(300_000)
		as_user(APPLICANT, build_route, r.name)
		r.reload()
		self.assertEqual(r.route_template, "RG Small")
		self.assertEqual(
			[(s.step_no, s.approver) for s in r.steps], [(1, MANAGER), (2, ACC1), (2, ACC2), (3, DIRECTOR)]
		)
		self.assertTrue(all(s.round == 0 for s in r.steps))

	def test_step_held_by_the_applicant_is_skipped(self):
		# The manager applies: their own superior step resolves to the director; the decision (level 2) has nobody.
		r = new_ringi(300_000, user=MANAGER)
		with self.assertRaises(frappe.ValidationError):
			as_user(MANAGER, build_route, r.name)
		make_template(
			"RG Self",
			[
				{"step_no": 1, "step_type": "Approval", "approver_source": "User", "user": MANAGER},
				{"step_no": 2, "step_type": "Decision", "approver_source": "User", "user": CEO},
			],
			ringi_type=TYPE,
			priority=10,
		)
		as_user(MANAGER, build_route, r.name)
		r.reload()
		self.assertEqual([s.approver for s in r.steps], [CEO])

	# Progress -----------------------------------------------------------------

	def test_sequential_and_any_consultation(self):
		r = new_ringi(300_000)
		self.assertEqual(r.applicant_name, frappe.db.get_value("User", APPLICANT, "full_name"))
		as_user(APPLICANT, apply, r.name)
		self.assertEqual(status_of(r.name), "In Approval")
		self.assertEqual(open_todos(r.name), {MANAGER})
		with self.assertRaises(frappe.PermissionError):
			as_user(DIRECTOR, approve, r.name)  # not their turn yet
		as_user(MANAGER, approve, r.name, "OK")
		self.assertEqual(open_todos(r.name), {ACC1, ACC2})
		as_user(ACC2, approve, r.name)  # any one of accounting is enough
		self.assertEqual(open_todos(r.name), {DIRECTOR})
		with self.assertRaises(frappe.PermissionError):
			as_user(ACC1, approve, r.name)
		as_user(DIRECTOR, approve, r.name)
		r.reload()
		self.assertEqual(r.status, "Decided")
		self.assertTrue(r.decided_on)
		self.assertEqual(open_todos(r.name), set())
		self.assertEqual(
			[(s.approver, s.status) for s in r.steps],
			[(MANAGER, "Approved"), (ACC1, "Skipped"), (ACC2, "Approved"), (DIRECTOR, "Approved")],
		)
		self.assertEqual(r.steps[0].comment, "OK")
		# Approvers read the ringi through has_permission; assigning must not add shares.
		self.assertEqual(frappe.get_all("DocShare", filters={"share_doctype": "Ringi", "share_name": r.name}, pluck="user"), [])

	def test_all_consultation_waits_for_everyone(self):
		r = new_ringi(5_000_000)
		as_user(APPLICANT, apply, r.name)
		as_user(MANAGER, approve, r.name)
		self.assertEqual(open_todos(r.name), {ACC1, LEGAL})
		as_user(ACC1, approve, r.name)
		self.assertEqual(open_todos(r.name), {LEGAL})
		self.assertEqual(status_of(r.name), "In Approval")
		as_user(LEGAL, approve, r.name)
		self.assertEqual(open_todos(r.name), {CEO})
		as_user(CEO, approve, r.name)
		self.assertEqual(status_of(r.name), "Decided")

	def test_send_back_and_reapply_keeps_the_record(self):
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		with self.assertRaises(frappe.ValidationError):
			as_user(MANAGER, send_back, r.name, "")  # reason required
		as_user(MANAGER, send_back, r.name, "Add the quotation")
		self.assertEqual(status_of(r.name), "Returned")
		self.assertEqual(open_todos(r.name), set())

		def edit():
			doc = frappe.get_doc("Ringi", r.name)
			doc.amount = 280_000
			doc.save()

		as_user(APPLICANT, edit)
		as_user(APPLICANT, apply, r.name)
		r.reload()
		self.assertEqual(r.current_round, 2)
		self.assertEqual(r.status, "In Approval")
		first = [(s.approver, s.status, s.comment) for s in r.steps if s.round == 1]
		self.assertEqual(first[0], (MANAGER, "Returned", "Add the quotation"))
		self.assertEqual({s.status for s in r.steps if s.round == 1 and s.approver != MANAGER}, {"Skipped"})
		self.assertEqual([s.approver for s in r.steps if s.round == 2], [MANAGER, ACC1, ACC2, DIRECTOR])
		self.assertEqual(open_todos(r.name), {MANAGER})

	def test_reject_and_withdraw(self):
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		as_user(MANAGER, reject, r.name, "Not needed")
		self.assertEqual(status_of(r.name), "Rejected")
		with self.assertRaises(frappe.ValidationError):
			as_user(APPLICANT, apply, r.name)

		r2 = new_ringi(300_000, title="Second")
		as_user(APPLICANT, apply, r2.name)
		with self.assertRaises(frappe.PermissionError):
			as_user(MANAGER, withdraw, r2.name)
		as_user(APPLICANT, withdraw, r2.name)
		self.assertEqual(status_of(r2.name), "Withdrawn")
		self.assertEqual(open_todos(r2.name), set())

	# Rules --------------------------------------------------------------------

	def test_locked_while_in_approval_and_after(self):
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)

		def edit(field, value):
			doc = frappe.get_doc("Ringi", r.name)
			doc.set(field, value)
			doc.save()

		with self.assertRaises(frappe.ValidationError):
			as_user(APPLICANT, edit, "amount", 1)
		with self.assertRaises(frappe.ValidationError):
			as_user(APPLICANT, edit, "status", "Decided")
		with self.assertRaises(frappe.ValidationError):
			as_user(APPLICANT, frappe.delete_doc, "Ringi", r.name)

	def test_applicant_cannot_approve_and_route_rules(self):
		r = new_ringi(300_000)
		as_user(APPLICANT, build_route, r.name)

		def add_self():
			doc = frappe.get_doc("Ringi", r.name)
			doc.append("steps", {"round": 0, "step_no": 4, "step_type": "Approval", "approver": APPLICANT})
			doc.save()

		as_user(APPLICANT, add_self)
		with self.assertRaises(frappe.ValidationError):
			as_user(APPLICANT, apply, r.name)

	def test_visibility(self):
		# hrms restricts each employee user to their own Employee record; approvers must still see the ringi.
		frappe.permissions.add_user_permission("Employee", "RG-rg-director", DIRECTOR, ignore_permissions=True)
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		mine = lambda u: as_user(u, frappe.get_list, "Ringi", pluck="name")  # noqa: E731
		self.assertIn(r.name, mine(APPLICANT))
		self.assertIn(r.name, mine(DIRECTOR))  # on the route, even before their turn
		self.assertNotIn(r.name, mine(OUTSIDER))
		self.assertTrue(as_user(MANAGER, frappe.has_permission, "Ringi", "read", r.name))
		self.assertFalse(as_user(OUTSIDER, frappe.has_permission, "Ringi", "read", r.name))
		self.assertFalse(as_user(MANAGER, frappe.has_permission, "Ringi", "write", r.name))

	def test_approvers_do_not_read_the_draft(self):
		r = new_ringi(300_000)
		as_user(APPLICANT, build_route, r.name)  # the route names MANAGER, but the ringi is not applied yet
		reads = lambda u: as_user(u, frappe.has_permission, "Ringi", "read", r.name)  # noqa: E731
		listed = lambda u: r.name in as_user(u, frappe.get_list, "Ringi", pluck="name")  # noqa: E731
		self.assertFalse(reads(MANAGER))
		self.assertFalse(listed(MANAGER))
		self.assertRaises(frappe.PermissionError, as_user, MANAGER, frappe.client.get, "Ringi", r.name)
		self.assertTrue(reads(APPLICANT))
		self.assertTrue(listed(APPLICANT))
		as_user(APPLICANT, apply, r.name)
		self.assertTrue(reads(MANAGER))
		self.assertTrue(listed(MANAGER))
		# Sent back: the approvers of the applied round still read it.
		as_user(MANAGER, send_back, r.name, "More detail")
		self.assertTrue(reads(MANAGER))
		self.assertEqual(status_of(r.name), "Returned")


def delegate(user, deputy, start=None, end=None, **kw):
	return frappe.get_doc(
		{
			"doctype": "Approval Delegation",
			"user": user,
			"delegate": deputy,
			"from_date": start or add_days(nowdate(), -1),
			"to_date": end or add_days(nowdate(), 7),
			**kw,
		}
	).insert(ignore_permissions=True)


class TestRingiPhase2(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_fixtures()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	# Delegation ---------------------------------------------------------------

	def test_delegate_can_approve_on_behalf(self):
		as_user(MANAGER, delegate, MANAGER, DEPUTY)
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		self.assertEqual(open_todos(r.name), {MANAGER, DEPUTY})
		self.assertTrue(as_user(DEPUTY, frappe.has_permission, "Ringi", "read", r.name))
		self.assertIn(r.name, as_user(DEPUTY, frappe.get_list, "Ringi", pluck="name"))
		as_user(DEPUTY, approve, r.name, "Approved while the manager is away")
		r.reload()
		row = r.steps[0]
		self.assertEqual((row.approver, row.acted_by, row.on_behalf, row.status), (MANAGER, DEPUTY, 1, "Approved"))
		self.assertEqual(open_todos(r.name), {ACC1, ACC2})

	def test_delegation_outside_the_period_or_type_does_nothing(self):
		as_user(MANAGER, delegate, MANAGER, DEPUTY, start=add_days(nowdate(), -10), end=add_days(nowdate(), -1))
		as_user(MANAGER, delegate, MANAGER, DEPUTY, ringi_type=CONTRACT)
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		self.assertEqual(open_todos(r.name), {MANAGER})
		with self.assertRaises(frappe.PermissionError):
			as_user(DEPUTY, approve, r.name)

	def test_delegation_added_later_reaches_open_ringis(self):
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		self.assertEqual(open_todos(r.name), {MANAGER})
		d = as_user(MANAGER, delegate, MANAGER, DEPUTY)
		self.assertEqual(open_todos(r.name), {MANAGER, DEPUTY})
		d.delete(ignore_permissions=True)
		self.assertEqual(open_todos(r.name), {MANAGER})

	def test_applicant_is_never_the_delegate(self):
		as_user(MANAGER, delegate, MANAGER, APPLICANT)
		r = new_ringi(300_000)
		as_user(APPLICANT, apply, r.name)
		self.assertEqual(open_todos(r.name), {MANAGER})
		with self.assertRaises(frappe.PermissionError):
			as_user(APPLICANT, approve, r.name)

	def test_delegation_rules(self):
		with self.assertRaises(frappe.ValidationError):
			as_user(MANAGER, delegate, MANAGER, MANAGER)
		with self.assertRaises(frappe.ValidationError):
			as_user(MANAGER, delegate, MANAGER, DEPUTY, start=nowdate(), end=add_days(nowdate(), -1))
		with self.assertRaises(frappe.PermissionError):
			as_user(OUTSIDER, delegate, MANAGER, OUTSIDER)

	# Circulation --------------------------------------------------------------

	def test_circulation_after_decision(self):
		r = new_ringi(0, ringi_type=CONTRACT, title="NDA with a supplier")
		as_user(APPLICANT, apply, r.name)
		self.assertFalse(as_user(LEGAL, frappe.has_permission, "Ringi", "read", r.name))  # not before the decision
		self.assertNotIn(r.name, as_user(LEGAL, frappe.get_list, "Ringi", pluck="name"))
		self.assertEqual(open_todos(r.name), {MANAGER})
		as_user(MANAGER, approve, r.name)
		self.assertEqual(status_of(r.name), "Decided")
		self.assertEqual(open_todos(r.name), {LEGAL})
		self.assertTrue(as_user(LEGAL, frappe.has_permission, "Ringi", "read", r.name))
		with self.assertRaises(frappe.PermissionError):
			as_user(OUTSIDER, confirm_read, r.name)
		as_user(LEGAL, confirm_read, r.name)
		r.reload()
		legal = next(s for s in r.steps if s.approver == LEGAL)
		self.assertEqual((legal.status, legal.acted_by), ("Read", LEGAL))
		self.assertTrue(legal.acted_on)
		self.assertEqual(open_todos(r.name), set())
		self.assertEqual(r.status, "Decided")

	def test_add_circulation_after_decision(self):
		r = new_ringi(0, ringi_type=CONTRACT)
		as_user(APPLICANT, apply, r.name)
		with self.assertRaises(frappe.ValidationError):
			as_user(APPLICANT, add_circulation, r.name, [OUTSIDER])  # not decided yet
		as_user(MANAGER, approve, r.name)
		with self.assertRaises(frappe.PermissionError):
			as_user(MANAGER, add_circulation, r.name, [OUTSIDER])
		added = as_user(APPLICANT, add_circulation, r.name, [OUTSIDER, LEGAL, APPLICANT])
		self.assertEqual(added, [OUTSIDER])  # legal is already there, the applicant is skipped
		self.assertEqual(open_todos(r.name), {LEGAL, OUTSIDER})
		self.assertTrue(as_user(OUTSIDER, frappe.has_permission, "Ringi", "read", r.name))

	def test_rejection_cancels_circulation(self):
		r = new_ringi(0, ringi_type=CONTRACT)
		as_user(APPLICANT, apply, r.name)
		as_user(MANAGER, reject, r.name, "Use the standard NDA")
		r.reload()
		self.assertEqual({s.status for s in r.steps if s.step_type == "Circulation"}, {"Skipped"})
		self.assertEqual(open_todos(r.name), set())

	# Print --------------------------------------------------------------------

	def test_print_format(self):
		as_user(MANAGER, delegate, MANAGER, DEPUTY)
		r = new_ringi(0, ringi_type=CONTRACT, title="NDA with a supplier")
		as_user(APPLICANT, apply, r.name)
		as_user(DEPUTY, approve, r.name, "Fine")
		html = frappe.get_print("Ringi", r.name, "Ringi Document")
		for text in (r.name, "NDA with a supplier", "rg-manager", "rg-deputy", "Fine", "rg-legal"):
			self.assertIn(text, html)
