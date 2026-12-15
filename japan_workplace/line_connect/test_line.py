# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Clock-in, clock-out and expense claims from LINE (#7). The LINE API is replaced; nothing leaves the site."""

import base64
import hashlib
import hmac
import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, now_datetime

from japan_workplace.line_connect import webhook
from japan_workplace.tests.helpers import in_english

SECRET = "test-channel-secret"
ME = "ln-me@example.com"
OTHER = "ln-other@example.com"
UID = "U" + "1" * 32


def user(email, roles=("Employee",)):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	in_english(email)
	return email


def company():
	return frappe.db.get_value("Company", {}, "name", order_by="creation asc")


def employee(email):
	name = frappe.db.get_value("Employee", {"user_id": email})
	if name:
		return name
	emp = frappe.get_doc(
		{
			"doctype": "Employee",
			"first_name": email.split("@")[0],
			"gender": "Other",
			"date_of_birth": "1990-01-01",
			"date_of_joining": "2020-04-01",
			"status": "Active",
			"user_id": email,
			"company": company(),
		}
	)
	emp.name = "LN-" + email.split("@")[0]
	emp.employee_name = emp.first_name
	emp.db_insert()  # only user_id and company are needed here, not a full HR setup
	return emp.name


def text(body, uid=UID):
	return {
		"type": "message",
		"replyToken": "r",
		"source": {"type": "user", "userId": uid},
		"message": {"type": "text", "text": body},
	}


def image(message_id, uid=UID):
	return {
		"type": "message",
		"replyToken": "r",
		"source": {"type": "user", "userId": uid},
		"message": {"type": "image", "id": message_id},
	}


class LineConnect(IntegrationTestCase):
	def setUp(self):
		s = frappe.get_doc("LINE Connect Settings")
		s.update(
			{
				"enabled": 1,
				"channel_secret": SECRET,
				"channel_access_token": "test-token",
				"allow_checkin": 1,
				"allow_expense": 1,
				"code_minutes": 10,
				"expense_type": None,
			}
		)
		s.save(ignore_permissions=True)
		frappe.clear_document_cache("LINE Connect Settings", "LINE Connect Settings")
		user(ME), user(OTHER)
		self.replies = []
		p1 = patch(
			"japan_workplace.line_connect.api.reply",
			side_effect=lambda token, access, texts: self.replies.extend(texts),
		)
		p2 = patch(
			"japan_workplace.line_connect.api.content", return_value=(b"\x89PNG\r\n\x1a\nfake", "image/png")
		)
		p1.start(), p2.start()
		self.addCleanup(p1.stop), self.addCleanup(p2.stop)
		# Someone not linked yet is answered in the site's language: keep it English whatever the test site uses.
		before = frappe.db.get_default("lang")
		frappe.db.set_default("lang", "en")
		self.addCleanup(lambda: (frappe.db.set_default("lang", before), frappe.clear_cache()))

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def send(self, *events):
		self.replies.clear()
		webhook.process_events(list(events))
		return self.replies[-1] if self.replies else None

	def connect(self, email=ME, uid=UID):
		frappe.set_user(email)
		code = webhook.issue_code()["code"]
		frappe.set_user("Administrator")
		return self.send(text(code, uid))

	def test_signature(self):
		body = json.dumps({"events": []}).encode()
		good = base64.b64encode(hmac.new(SECRET.encode(), body, hashlib.sha256).digest()).decode()
		self.assertTrue(webhook.valid_signature(body, good, SECRET))
		self.assertFalse(webhook.valid_signature(body + b" ", good, SECRET))
		self.assertFalse(webhook.valid_signature(body, None, SECRET))

	def test_linking(self):
		self.assertIn("not connected", self.send(text("出勤")))
		self.assertIn("Connected to the account", self.connect())
		self.assertEqual(webhook.linked_user(UID), ME)
		# The code works once, and not after it expires
		frappe.set_user(OTHER)
		code = webhook.issue_code()["code"]
		frappe.set_user("Administrator")
		frappe.db.set_value(
			"LINE Connect Link", {"user": OTHER}, "code_expires", add_to_date(now_datetime(), minutes=-1)
		)
		self.assertIn("expired", self.send(text(code, "U" + "2" * 32)))
		# Each person sees only their own link
		frappe.set_user(OTHER)
		self.assertEqual({r.user for r in frappe.get_list("LINE Connect Link", fields=["user"])}, {OTHER})
		frappe.set_user(ME)
		webhook.unlink()
		frappe.set_user("Administrator")
		self.assertIsNone(webhook.linked_user(UID))

	def test_groups_are_ignored(self):
		ev = text("出勤")
		ev["source"] = {"type": "group", "groupId": "G1", "userId": UID}
		self.assertIsNone(self.send(ev))

	def test_checkin(self):
		self.connect()
		self.assertIn("not registered as an active employee", self.send(text("出勤")))
		emp = employee(ME)
		self.assertIn("Clocked in", self.send(text("出勤")))
		self.assertIn("Clocked out", self.send(text("退勤")))
		logs = frappe.get_all(
			"Employee Checkin",
			filters={"employee": emp},
			fields=["log_type", "device_id"],
			order_by="creation asc",
		)
		self.assertEqual([(r.log_type, r.device_id) for r in logs], [("IN", "LINE"), ("OUT", "LINE")])

	def test_receipt_without_claim_settings(self):
		self.connect()
		employee(ME)
		self.assertIn("Send a photo of the receipt first", self.send(text("1200 タクシー代")))
		self.assertIn("Received the receipt", self.send(image("m1")))
		self.assertIn("already been received", self.send(image("m1")))
		wide = (
			webhook.WIDE[1] + webhook.WIDE[10] + webhook.WIDE[2] + webhook.WIDE[0] * 2
		)  # full-width "1,200"
		self.assertIn("The person in charge", self.send(text(wide + "円 タクシー代")))
		r = frappe.get_doc("LINE Receipt", {"line_message_id": "m1"})
		self.assertEqual((r.status, r.amount, r.description), ("Not Made", 1200, "タクシー代"))
		self.assertIn("expense type", r.error)
		self.assertTrue(r.photo and frappe.db.exists("File", {"file_url": r.photo, "is_private": 1}))
		self.send(image("m2"))
		self.assertIn("Cancelled", self.send(text("取消")))
		# Only one's own receipts
		frappe.set_user(OTHER)
		self.assertEqual(frappe.get_list("LINE Receipt"), [])
		frappe.set_user(ME)
		self.assertEqual(len(frappe.get_list("LINE Receipt")), 2)

	def test_expense_claim(self):
		if not frappe.db.exists("DocType", "Expense Claim"):
			self.skipTest("HRMS is not installed")
		comp = company()
		expense_account = frappe.db.get_value(
			"Account", {"company": comp, "root_type": "Expense", "is_group": 0}, "name"
		)
		payable = frappe.db.get_value(
			"Account", {"company": comp, "account_type": "Payable", "is_group": 0}, "name"
		)
		if not (expense_account and payable):
			self.skipTest("The company has no accounts")
		frappe.db.set_value("Company", comp, "default_expense_claim_payable_account", payable)
		if not frappe.db.exists("Expense Claim Type", "LN Test Expense"):
			frappe.get_doc(
				{
					"doctype": "Expense Claim Type",
					"expense_type": "LN Test Expense",
					"accounts": [{"company": comp, "default_account": expense_account}],
				}
			).insert(ignore_permissions=True)
		frappe.db.set_single_value("LINE Connect Settings", "expense_type", "LN Test Expense")
		frappe.clear_document_cache("LINE Connect Settings", "LINE Connect Settings")
		self.connect()
		emp = employee(ME)
		self.send(image("m3"))
		reply = self.send(text("3500 打合せの飲食代"))
		r = frappe.get_doc("LINE Receipt", {"line_message_id": "m3"})
		self.assertEqual(r.status, "Claimed", r.error)
		self.assertIn(r.expense_claim, reply)
		claim = frappe.get_doc("Expense Claim", r.expense_claim)
		self.assertEqual((claim.employee, claim.docstatus, claim.expenses[0].amount), (emp, 0, 3500))
		self.assertTrue(
			frappe.db.exists("File", {"attached_to_doctype": "Expense Claim", "attached_to_name": claim.name})
		)
