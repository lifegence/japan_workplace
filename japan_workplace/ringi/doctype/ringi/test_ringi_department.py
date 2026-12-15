# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Approvers decided by the organisation: department heads (部署長) and concurrent posts (兼務)."""

import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_to_date, get_datetime, nowdate

from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import (
	can_approve,
	get_approvers,
)
from japan_workplace.org import department_choices, has_concurrent_posts, head_of, superior_of
from japan_workplace.ringi.doctype.ringi.ringi import (
	apply,
	approve,
	build_route,
	department_query,
)
from japan_workplace.ringi.doctype.ringi.test_ringi import (
	as_user,
	make_employee,
	make_template,
	make_user,
	status_of,
)
from japan_workplace.ringi.report.ringi_authority_matrix.ringi_authority_matrix import describe

IGNORE_TEST_RECORD_DEPENDENCIES = [
	"Company",
	"Employee",
	"User",
	"Role",
	"Department",
	"Ringi Type",
	"Ringi Route Template",
]

STAFF = "dh-staff@example.com"  # Sales 1, no head of their own section
SECTION_HEAD = "dh-section@example.com"  # head of Sales (部署長 of the section's parent)
DIVISION_HEAD = "dh-division@example.com"  # head of the HQ division
MKT_HEAD = "dh-mkt@example.com"  # superior of the staff in their concurrent post (Marketing)
CEO = "dh-ceo@example.com"
BOOKER = "dh-booker@example.com"
TYPE = "DH Test Expense"
HQ = SALES = SALES1 = MKT = (
	None  # names of the test departments (with the company suffix), set by setup_fixtures
)


def make_department(label, parent=None, head_user=None):
	company = frappe.get_all("Company", pluck="name", order_by="creation asc", limit=1)[0]
	name = frappe.db.get_value("Department", {"department_name": label, "company": company})
	if not name:
		name = (
			frappe.get_doc(
				{
					"doctype": "Department",
					"department_name": label,
					"company": company,
					"is_group": 1,
					"parent_department": parent or "All Departments",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
	head = frappe.db.get_value("Employee", {"user_id": head_user}) if head_user else None
	frappe.db.set_value(
		"Department", name, {"department_head": head, "parent_department": parent or "All Departments"}
	)
	return name


def set_department(user, department):
	frappe.db.set_value("Employee", {"user_id": user}, "department", department)


def make_post(user, department, reports_to_user=None, from_date=None, to_date=None):
	emp = frappe.db.get_value("Employee", {"user_id": user})
	post = frappe.get_doc(
		{
			"doctype": "JP Concurrent Post",
			"employee": emp,
			"department": department,
			"from_date": from_date or add_days(nowdate(), -30),
			"to_date": to_date,
			"status": "Active",
			"reports_to": frappe.db.get_value("Employee", {"user_id": reports_to_user})
			if reports_to_user
			else None,
		}
	)
	post.name = frappe.generate_hash(length=10)
	post.db_insert()  # the test needs the dates and the post, not the HR validation (company, overlaps)
	return post.name


def new_ringi(user=STAFF, **kw):
	def make():
		return frappe.get_doc(
			{
				"doctype": "Ringi",
				"title": "Trip to Osaka",
				"ringi_type": TYPE,
				"amount": 50_000,
				"description": "<p>Visit.</p>",
				**kw,
			}
		).insert()

	return as_user(user, make)


def setup_fixtures():
	global HQ, SALES, SALES1, MKT
	for u in (STAFF, SECTION_HEAD, DIVISION_HEAD, MKT_HEAD, CEO):
		make_user(u)
	make_user(BOOKER)
	division = make_employee(DIVISION_HEAD)
	section = make_employee(SECTION_HEAD, division)
	make_employee(STAFF, section)
	make_employee(MKT_HEAD)
	make_employee(BOOKER)
	HQ = make_department("DH HQ", head_user=DIVISION_HEAD)
	SALES = make_department("DH Sales", HQ, head_user=SECTION_HEAD)
	SALES1 = make_department("DH Sales 1", SALES)  # no head: passed over to Sales
	MKT = make_department("DH Marketing", HQ, head_user=MKT_HEAD)
	set_department(STAFF, SALES1)
	set_department(SECTION_HEAD, SALES)
	set_department(DIVISION_HEAD, HQ)
	if not frappe.db.exists("Ringi Type", TYPE):
		frappe.get_doc({"doctype": "Ringi Type", "type_name": TYPE}).insert()
	for t in frappe.get_all("Ringi Route Template", pluck="name"):
		frappe.db.set_value("Ringi Route Template", t, "disabled", 1)
	make_template(
		"DH Expense",
		[
			{"step_no": 1, "step_type": "Approval", "approver_source": "Department Head", "level": 1},
			{"step_no": 2, "step_type": "Decision", "approver_source": "Department Head", "level": 2},
		],
		ringi_type=TYPE,
	)
	if has_concurrent_posts():
		frappe.db.delete("JP Concurrent Post", {"employee": ("like", "RG-dh-%")})
	frappe.db.commit()


class TestRingiDepartment(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_fixtures()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_department_head_walks_up_the_tree(self):
		self.assertEqual(head_of(SALES1), SECTION_HEAD)  # Sales 1 has no head
		self.assertEqual(head_of(SALES1, 2), DIVISION_HEAD)
		self.assertIsNone(head_of(SALES1, 3))
		self.assertEqual(head_of(MKT), MKT_HEAD)

	def test_inactive_head_is_passed_over(self):
		frappe.db.set_value("Employee", {"user_id": SECTION_HEAD}, "status", "Left")
		self.assertEqual(head_of(SALES1), DIVISION_HEAD)

	def test_route_by_department_heads(self):
		r = new_ringi()
		self.assertEqual(r.department, SALES1)
		as_user(STAFF, build_route, r.name)
		r.reload()
		self.assertEqual([(s.step_no, s.approver) for s in r.steps], [(1, SECTION_HEAD), (2, DIVISION_HEAD)])
		as_user(STAFF, apply, r.name)
		as_user(SECTION_HEAD, approve, r.name)
		as_user(DIVISION_HEAD, approve, r.name)
		self.assertEqual(status_of(r.name), "Decided")

	def test_head_applying_skips_their_own_step(self):
		# The head of Sales applies: step 1 (their own department) is theirs and is skipped; the HQ head decides.
		r = new_ringi(SECTION_HEAD)
		as_user(SECTION_HEAD, build_route, r.name)
		r.reload()
		self.assertEqual([(s.step_no, s.approver) for s in r.steps], [(2, DIVISION_HEAD)])

	def test_no_head_found(self):
		frappe.db.set_value("Department", HQ, "department_head", None)
		r = new_ringi()
		with self.assertRaises(frappe.ValidationError):
			as_user(STAFF, build_route, r.name)

	def test_department_must_be_the_applicants(self):
		with self.assertRaises(frappe.ValidationError):
			new_ringi(department=MKT)
		self.assertEqual(department_choices(frappe.db.get_value("Employee", {"user_id": STAFF})), [SALES1])

	def test_authority_matrix_label(self):
		self.assertEqual(
			describe(frappe._dict(approver_source="Department Head", level=1)), "Department Head"
		)

	# Facilities managed by a department ------------------------------------------

	def test_facility_approved_by_the_managing_department_head(self):
		if frappe.db.exists("Facility", "DH Test Car"):
			frappe.delete_doc("Facility", "DH Test Car", force=True)
		car = frappe.get_doc(
			{
				"doctype": "Facility",
				"facility_name": "DH Test Car",
				"facility_type": "Vehicle",
				"requires_approval": 1,
				"managing_department": SALES1,
			}
		).insert()
		self.assertEqual(get_approvers(car), {SECTION_HEAD})
		start = get_datetime(add_days(nowdate(), 3)).replace(hour=10)
		frappe.set_user(BOOKER)
		booking = frappe.get_doc(
			{
				"doctype": "Facility Booking",
				"facility": car.name,
				"title": "Client visit",
				"from_datetime": start,
				"to_datetime": add_to_date(start, hours=2),
			}
		).insert()
		booking.submit()
		frappe.set_user("Administrator")
		self.assertTrue(can_approve(booking, SECTION_HEAD))
		self.assertFalse(can_approve(booking, MKT_HEAD))
		todos = set(
			frappe.get_all(
				"ToDo",
				{"reference_type": "Facility Booking", "reference_name": booking.name, "status": "Open"},
				pluck="allocated_to",
			)
		)
		self.assertEqual(todos, {SECTION_HEAD})

	def test_facility_needs_some_approver(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{"doctype": "Facility", "facility_name": "DH Test Bus", "requires_approval": 1}
			).insert()


class TestRingiConcurrentPost(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not has_concurrent_posts():
			raise unittest.SkipTest("japan_hr_compliance is not installed")
		setup_fixtures()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_concurrent_department_and_its_superior(self):
		make_post(STAFF, MKT, MKT_HEAD)
		emp = frappe.db.get_value("Employee", {"user_id": STAFF})
		self.assertEqual(department_choices(emp), [SALES1, MKT])
		self.assertEqual(superior_of(STAFF), SECTION_HEAD)
		self.assertEqual(superior_of(STAFF, department=MKT), MKT_HEAD)
		names = [d[0] for d in as_user(STAFF, department_query, "Department", "", "name", 0, 20, {})]
		self.assertEqual(names, [SALES1, MKT])

	def test_ringi_for_the_concurrent_department(self):
		make_post(STAFF, MKT, MKT_HEAD)
		r = new_ringi(department=MKT)
		self.assertEqual(r.department, MKT)
		as_user(STAFF, build_route, r.name)
		r.reload()
		# Marketing's head, then the head above it (HQ).
		self.assertEqual([s.approver for s in r.steps], [MKT_HEAD, DIVISION_HEAD])

	def test_changing_the_department_rebuilds_the_route(self):
		make_post(STAFF, MKT, MKT_HEAD)
		r = new_ringi()
		as_user(STAFF, build_route, r.name)

		def change():
			doc = frappe.get_doc("Ringi", r.name)
			doc.department = MKT
			doc.save()

		as_user(STAFF, change)
		r.reload()
		self.assertEqual([s.approver for s in r.steps], [MKT_HEAD, DIVISION_HEAD])

	def test_ended_post_is_not_a_choice(self):
		make_post(STAFF, MKT, MKT_HEAD, from_date=add_days(nowdate(), -60), to_date=add_days(nowdate(), -1))
		with self.assertRaises(frappe.ValidationError):
			new_ringi(department=MKT)
