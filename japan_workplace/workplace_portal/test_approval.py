# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Acting on what waits for me from the personal page goes through the same checks as the forms."""

import frappe
from frappe.tests import IntegrationTestCase

from japan_workplace.bulletin.doctype.bulletin_post.test_bulletin_post import make as make_post
from japan_workplace.bulletin.doctype.bulletin_post.test_bulletin_post import make_category
from japan_workplace.circulation.doctype.circulation import test_circulation as tc
from japan_workplace.ringi.doctype.ringi import test_ringi as tr
from japan_workplace.ringi.doctype.ringi.ringi import apply, build_route
from japan_workplace.schedule.test_schedule import MATE, ME, THIRD
from japan_workplace.schedule.test_schedule_api import clean, make_people
from japan_workplace.ringi.report.my_approval_tasks.my_approval_tasks import waiting_tasks
from japan_workplace.workplace_portal import approval as mobile

as_user = tr.as_user


def find(user, name):
	t = next((t for t in as_user(user, waiting_tasks, user) if t["document"] == name), None)
	return t and {**t, "actions": as_user(user, mobile.actions_for, t)}


class TestApproval(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_people(cls)
		tr.setup_fixtures()

	def setUp(self):
		clean()

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_post_approval(self):
		category = make_category("SC Mobile Approved", requires_approval=1, approver=MATE)
		post = make_post(ME, category=category.name, content="<p>本文</p><script>alert(1)</script>")
		task = find(MATE, post.name)
		self.assertEqual(task["actions"], ["approve", "send_back"])
		self.assertIsNone(find(ME, post.name))  # the sender does not approve their own
		detail = as_user(MATE, mobile.get_task, "Bulletin Post", post.name)
		self.assertIn("本文", detail["body"])
		self.assertNotIn("<script", detail["body"])
		# Someone it does not wait for cannot act on it, nor read what it is for
		self.assertRaises(frappe.PermissionError, as_user, THIRD, mobile.act, "Bulletin Post", post.name, "approve")
		self.assertRaises(frappe.PermissionError, as_user, THIRD, mobile.get_task, "Bulletin Post", post.name)
		# An action that the form does not offer for it is refused
		self.assertRaises(frappe.ValidationError, as_user, MATE, mobile.act, "Bulletin Post", post.name, "reject", "no")
		# Sending back needs the reason
		self.assertRaises(frappe.ValidationError, as_user, MATE, mobile.act, "Bulletin Post", post.name, "send_back", " ")
		# The post was changed after it was opened
		frappe.db.set_value("Bulletin Post", post.name, "modified", frappe.utils.add_to_date(detail["modified"], seconds=1))
		self.assertRaises(frappe.TimestampMismatchError, as_user, MATE, mobile.act, "Bulletin Post", post.name, "approve", None, detail["modified"])
		seen = str(frappe.db.get_value("Bulletin Post", post.name, "modified"))
		as_user(MATE, mobile.act, "Bulletin Post", post.name, "approve", None, seen)
		self.assertEqual(frappe.db.get_value("Bulletin Post", post.name, "status"), "Published")
		self.assertIsNone(find(MATE, post.name))

	def test_ringi(self):
		r = tr.new_ringi(300_000)
		as_user(tr.APPLICANT, build_route, r.name)
		as_user(tr.APPLICANT, apply, r.name)
		task = find(tr.MANAGER, r.name)
		self.assertEqual(task["actions"], ["approve", "send_back", "reject"])
		detail = as_user(tr.MANAGER, mobile.get_task, "Ringi", r.name)
		self.assertEqual([s["approver"] for s in detail["steps"]][0], frappe.utils.get_fullname(tr.MANAGER))
		self.assertTrue(detail["amount"])
		self.assertRaises(frappe.ValidationError, as_user, tr.MANAGER, mobile.act, "Ringi", r.name, "reject", "")
		as_user(tr.MANAGER, mobile.act, "Ringi", r.name, "approve", "了解")
		step = frappe.get_doc("Ringi", r.name).steps[0]
		self.assertEqual((step.status, step.comment), ("Approved", "了解"))
		self.assertIsNone(find(tr.MANAGER, r.name))
		self.assertIsNotNone(find(tr.ACC1, r.name))

	def test_circulation(self):
		for u in (tc.SENDER, tc.A):
			tc.make_user(u)
		c = tc.circulate([tc.A])
		self.assertEqual(find(tc.A, c.name)["actions"], ["read"])
		self.assertRaises(frappe.ValidationError, as_user, tc.A, mobile.act, "Circulation", c.name, "approve")
		as_user(tc.A, mobile.act, "Circulation", c.name, "read", "確認しました")
		self.assertIsNone(find(tc.A, c.name))
		self.assertEqual(frappe.db.get_value("Circulation Recipient", {"parent": c.name, "user": tc.A}, "status"), "Read")

	def test_guests_are_refused(self):
		self.assertRaises(frappe.PermissionError, as_user, "Guest", mobile.get_task, "Ringi", "x")
		self.assertRaises(frappe.PermissionError, as_user, "Guest", mobile.act, "Ringi", "x", "approve")
