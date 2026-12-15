# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from japan_workplace.circulation.doctype.circulation.circulation import add_recipients, confirm_read, remind_due
from japan_workplace.tests.helpers import in_english, make_role

IGNORE_TEST_RECORD_DEPENDENCIES = ["User", "Role", "Department", "Employee", "Company"]
SENDER, A, B, C = "ci-sender@example.com", "ci-a@example.com", "ci-b@example.com", "ci-c@example.com"
ROLE = "CI Test Team"


def make_user(email, roles=()):
	if not frappe.db.exists("User", email):
		frappe.get_doc({"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}).insert(ignore_permissions=True)
	frappe.get_doc("User", email).add_roles("Desk User", *roles)
	in_english(email)


def as_user(user, fn, *a, **kw):
	frappe.set_user(user)
	try:
		return fn(*a, **kw)
	finally:
		frappe.set_user("Administrator")


def todos(name):
	return set(frappe.get_all("ToDo", filters={"reference_type": "Circulation", "reference_name": name, "status": "Open"}, pluck="allocated_to"))


def circulate(users=(), role=None, submit=True, **kw):
	def run():
		doc = frappe.get_doc(
			{"doctype": "Circulation", "title": kw.pop("title", "Year-end schedule"), "content": "<p>Office closes on 12/28.</p>",
			 "recipients": [{"user": u} for u in users], "add_role": role, **kw}
		).insert()
		if submit:
			doc.submit()
		return doc

	return as_user(SENDER, run)


class TestCirculation(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_role(ROLE, (A, B))
		make_user(SENDER)
		make_user(A, [ROLE])
		make_user(B, [ROLE])
		make_user(C)
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_circulate_and_confirm(self):
		c = circulate([A, B])
		self.assertEqual((c.status, c.recipient_count, c.read_count), ("Circulating", 2, 0))
		self.assertEqual(frappe.db.get_value("Circulation", c.name, "sender_name"), frappe.db.get_value("User", c.sender, "full_name"))
		self.assertEqual(todos(c.name), {A, B})
		as_user(A, confirm_read, c.name, "Noted")
		c.reload()
		self.assertEqual((c.read_count, c.status), (1, "Circulating"))
		row = next(r for r in c.recipients if r.user == A)
		self.assertEqual((row.status, row.comment), ("Read", "Noted"))
		self.assertEqual(todos(c.name), {B})
		with self.assertRaises(frappe.PermissionError):
			as_user(A, confirm_read, c.name)  # already read
		as_user(B, confirm_read, c.name)
		c.reload()
		self.assertEqual(c.status, "Completed")
		self.assertTrue(frappe.db.exists("Notification Log", {"for_user": SENDER, "document_name": c.name, "subject": ("like", "%Everyone%")}))

	def test_recipients_from_role_skip_the_sender(self):
		make_user(SENDER, [ROLE])
		c = circulate(role=ROLE, submit=False)
		self.assertEqual({r.user for r in c.recipients}, {A, B})
		self.assertFalse(c.add_role)

	def test_visibility(self):
		draft = circulate([A], submit=False, title="Draft")
		self.assertFalse(as_user(A, frappe.has_permission, "Circulation", "read", draft.name))  # not yet sent
		c = circulate([A])
		self.assertTrue(as_user(A, frappe.has_permission, "Circulation", "read", c.name))
		self.assertFalse(as_user(C, frappe.has_permission, "Circulation", "read", c.name))
		self.assertIn(c.name, as_user(A, frappe.get_list, "Circulation", pluck="name"))
		self.assertNotIn(c.name, as_user(C, frappe.get_list, "Circulation", pluck="name"))
		self.assertFalse(as_user(A, frappe.has_permission, "Circulation", "write", c.name))

	def test_add_recipients_and_cancel(self):
		c = circulate([A])
		with self.assertRaises(frappe.PermissionError):
			as_user(A, add_recipients, c.name, [C])
		self.assertEqual(as_user(SENDER, add_recipients, c.name, [C, A]), [C])
		self.assertEqual(todos(c.name), {A, C})
		self.assertTrue(as_user(C, frappe.has_permission, "Circulation", "read", c.name))
		as_user(SENDER, frappe.get_doc("Circulation", c.name).cancel)
		self.assertEqual(frappe.db.get_value("Circulation", c.name, "status"), "Cancelled")
		self.assertEqual(todos(c.name), set())

	def test_needs_recipients(self):
		with self.assertRaises(frappe.ValidationError):
			circulate([])

	def test_only_the_sender_is_offered_to_cancel(self):
		c = circulate([A])
		for user, expected in ((SENDER, True), (A, False)):
			doc = frappe.get_doc("Circulation", c.name)
			as_user(user, doc.run_method, "onload")
			self.assertEqual(doc.get_onload("may_cancel"), expected)

	def test_no_reminder_without_a_due_date(self):
		c = circulate([A])
		before = frappe.db.count("Notification Log", {"for_user": A, "document_name": c.name})
		remind_due()
		self.assertEqual(frappe.db.count("Notification Log", {"for_user": A, "document_name": c.name}), before)

	def test_reminder_once_on_the_due_day(self):
		c = circulate([A, B], due_date=today())
		as_user(A, confirm_read, c.name)
		remind_due()
		reminder = lambda u: frappe.db.exists("Notification Log", {"for_user": u, "document_name": c.name, "subject": ("like", "%Reminder%")})  # noqa: E731
		self.assertTrue(reminder(B))
		self.assertFalse(reminder(A))
		self.assertEqual(frappe.db.get_value("Circulation", c.name, "reminded"), 1)
		later = circulate([A], due_date=add_days(today(), 3), title="Later")
		remind_due()
		self.assertEqual(frappe.db.get_value("Circulation", later.name, "reminded"), 0)

	def test_ai_action_and_task_list(self):
		from japan_workplace.ringi.report.my_approval_tasks.my_approval_tasks import execute

		c = circulate([A])
		self.assertIn((c.name, "To read (circulation)"), {(d["document"], d["task"]) for d in as_user(A, execute, {})[1]})

		def act():
			doc = frappe.get_doc({"doctype": "Approval Action", "reference_doctype": "Circulation", "reference_name": c.name, "action": "Confirm Read"}).insert()
			doc.submit()

		as_user(A, act)
		self.assertEqual(frappe.db.get_value("Circulation", c.name, "status"), "Completed")


class TestSurvey(IntegrationTestCase):
	"""アンケート (#14): questions on a circulation, answers, results and reminders."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_role(ROLE, (A, B))
		for user, roles in ((SENDER, ()), (A, [ROLE]), (B, [ROLE]), (C, ())):
			make_user(user, roles)
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	QUESTIONS = (
		{"question": "Lunch", "answer_type": "Single Choice", "choices": "Fish\nMeat\n\nVegetables"},
		{"question": "Days", "answer_type": "Multiple Choice", "choices": "Mon\nTue\nWed", "required": 0},
		{"question": "Anything else", "answer_type": "Free Text", "required": 0},
	)

	def survey(self, **kw):
		return circulate((A, B, C), questions=[dict(q) for q in self.QUESTIONS], **kw)

	def answer(self, user, doc, answers, comment=None):
		return as_user(user, confirm_read, doc.name, comment, answers)

	def test_answer_and_results(self):
		from japan_workplace.circulation.doctype.circulation.circulation import get_results

		doc = self.survey()
		self.assertEqual(doc.questions[0].choices, "Fish\nMeat\nVegetables")  # empty lines dropped
		self.assertIn("Answer the survey", frappe.get_all("ToDo", filters={"reference_name": doc.name}, pluck="description")[0])
		self.answer(A, doc, {"1": "Fish", "2": ["Mon", "Wed"], "3": "No nuts please"})
		self.answer(B, doc, {"1": "Fish", "2": ["Wed"]})
		self.assertEqual(todos(doc.name), {C})
		res = as_user(SENDER, get_results, doc.name)
		self.assertEqual((res["answered"], res["recipients"], len(res["unanswered"])), (2, 3, 1))
		lunch, days, text = res["questions"]
		self.assertEqual({c["choice"]: c["count"] for c in lunch["counts"]}, {"Fish": 2, "Meat": 0, "Vegetables": 0})
		self.assertEqual({c["choice"]: c["count"] for c in days["counts"]}, {"Mon": 1, "Tue": 0, "Wed": 2})
		self.assertEqual(len(lunch["by_choice"]["Fish"]), 2)  # named
		self.assertEqual([t["text"] for t in text["texts"]], ["No nuts please"])
		self.assertTrue(text["texts"][0]["by"])
		with self.assertRaises(frappe.PermissionError):
			as_user(A, get_results, doc.name)  # a recipient does not see the others' answers
		self.answer(C, doc, {"1": "Meat"})
		self.assertEqual(frappe.db.get_value("Circulation", doc.name, "status"), "Completed")

	def test_anonymous(self):
		from japan_workplace.circulation.doctype.circulation.circulation import get_results

		doc = self.survey(anonymous=1)
		self.answer(A, doc, {"1": "Meat", "3": "Secret opinion"})
		self.assertFalse(frappe.get_all("Circulation Answer", filters={"circulation": doc.name, "respondent": ("is", "set")}))
		res = as_user(SENDER, get_results, doc.name)
		self.assertNotIn("by_choice", res["questions"][0])
		self.assertIsNone(res["questions"][2]["texts"][0]["by"])
		self.assertEqual(len(res["unanswered"]), 2)  # who has not answered is still known, to remind them

	def test_checks(self):
		with self.assertRaises(frappe.ValidationError):
			circulate((A,), questions=[{"question": "Q", "answer_type": "Single Choice", "choices": "Only one"}])
		doc = self.survey()
		with self.assertRaises(frappe.ValidationError):
			self.answer(A, doc, {"2": ["Mon"]})  # the first question is required
		with self.assertRaises(frappe.ValidationError):
			self.answer(A, doc, {"1": "Pizza"})  # not a choice
		with self.assertRaises(frappe.ValidationError):
			as_user(A, confirm_read, doc.name)  # a survey is answered, not only confirmed
		self.answer(A, doc, {"1": "Fish"})
		with self.assertRaises(frappe.PermissionError):
			self.answer(A, doc, {"1": "Meat"})  # once
		self.assertEqual(frappe.db.count("Circulation Answer", {"circulation": doc.name}), 1)

	def test_remind_those_not_done(self):
		from japan_workplace.circulation.doctype.circulation.circulation import remind

		doc = self.survey()
		self.answer(A, doc, {"1": "Fish"})
		frappe.db.delete("Notification Log", {"document_name": doc.name})
		self.assertEqual(as_user(SENDER, remind, doc.name), 2)
		logs = frappe.get_all("Notification Log", filters={"document_name": doc.name}, pluck="for_user")
		self.assertEqual(set(logs), {B, C})
		self.assertTrue(frappe.db.get_value("Circulation", doc.name, "last_reminded"))
		with self.assertRaises(frappe.PermissionError):
			as_user(B, remind, doc.name)
