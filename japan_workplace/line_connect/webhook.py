"""Clock-in, clock-out and expense claims from a LINE Official Account (Messaging API) (#7).

- The webhook checks X-Line-Signature (HMAC-SHA256 with the channel secret) before accepting anything, and handles the events in a background job.
- A LINE user is tied to a Frappe user by a one-time 6-digit code that the person issues on their personal page and sends in LINE.
- 出勤 / 退勤 (or in / out): makes an HRMS Employee Checkin.
- A photo of a receipt: saved on a LINE Receipt. When the amount and what it was for arrive ("1200 タクシー代"), a draft HRMS Expense Claim is made.
"""

import base64
import hashlib
import hmac
import json
import re
import secrets

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_datetime, now_datetime

from japan_workplace.line_connect import api

SETTINGS, LINK, RECEIPT = "LINE Connect Settings", "LINE Connect Link", "LINE Receipt"
LINKED, ISSUED, UNLINKED = "Linked", "Code Issued", "Unlinked"
WAITING, CLAIMED, FAILED, CANCELLED = "Waiting for Amount", "Claimed", "Not Made", "Cancelled"
IN_WORDS, OUT_WORDS = {"出勤", "出", "しゅっきん", "in"}, {"退勤", "退", "たいきん", "out"}
# Full-width digits and comma are turned into ASCII (zen2han) before these are matched
WIDE = "".join(chr(0xFF10 + i) for i in range(10)) + chr(0xFF0C)
AMOUNT_RE = re.compile(r"^\s*([0-9][0-9,]*)\s*円?\s+(.+?)\s*$")
CODE_RE = re.compile(r"^\s*([0-9]{6})\s*$")
HELP = "How to use: send 出勤 or 退勤 to clock in or out. Send a photo of a receipt for an expense claim, then the amount and what it was for, like 1200 タクシー代. Send 取消 to cancel a receipt that waits for the amount."


def settings():
	return frappe.get_cached_doc(SETTINGS)


def secret(field):
	s = settings()
	return s.get_password(field, raise_exception=False) if s.get(field) else None


def valid_signature(body, signature, channel_secret):
	if not (signature and channel_secret):
		return False
	digest = hmac.new(channel_secret.encode(), body, hashlib.sha256).digest()
	return hmac.compare_digest(base64.b64encode(digest).decode(), signature)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def receive():
	"""The LINE webhook. Accepts only a valid signature; the events are handled later."""
	if not cint(settings().enabled):
		frappe.throw(_("The LINE connection is not in use"), frappe.PermissionError)
	body = frappe.request.get_data()
	if not valid_signature(body, frappe.get_request_header("X-Line-Signature"), secret("channel_secret")):
		frappe.throw(_("The signature is not valid"), frappe.AuthenticationError)
	events = json.loads(body or b"{}").get("events") or []
	if events:
		frappe.enqueue(
			"japan_workplace.line_connect.webhook.process_events",
			events=events,
			queue="short",
			enqueue_after_commit=True,
		)
	return "OK"


def t(user, message, *args):
	"""A reply in the user's language, or the site's language for someone not linked yet."""
	from frappe.translate import get_user_lang

	lang = get_user_lang(user) if user else (frappe.db.get_default("lang") or "ja")
	return _(message, lang=lang).format(*args)


def zen2han(s):
	return s.translate(str.maketrans(WIDE, "0123456789,"))


def linked_user(line_user_id):
	return frappe.db.get_value(LINK, {"line_user_id": line_user_id, "status": LINKED}, "user")


def employee_of(user):
	return frappe.db.get_value(
		"Employee",
		{"user_id": user, "status": "Active"},
		["name", "company", "employee_name", "expense_approver"],
		as_dict=True,
	)


def process_events(events):
	for ev in events:
		try:
			texts = handle(ev)
		except Exception:
			if frappe.flags.in_test:
				raise
			frappe.log_error(title="LINE event", message=frappe.get_traceback())
			frappe.db.rollback()
			texts = [t(None, "It could not be done. Please try again later.")]
		if texts and ev.get("replyToken"):
			try:
				api.reply(ev["replyToken"], secret("channel_access_token"), texts)
			except Exception:
				frappe.log_error(title="LINE reply", message=frappe.get_traceback())
		if not frappe.flags.in_test:
			frappe.db.commit()  # each event on its own, so one failure does not undo the others


def handle(ev):
	uid = (ev.get("source") or {}).get("userId")
	if not uid or (ev.get("source") or {}).get("type") != "user":
		return None  # not accepted in groups or rooms
	if ev.get("type") == "follow":
		return [
			t(
				None,
				"Thank you for adding us. On your personal page in the company system, press Connect LINE and send the 6-digit code shown there.",
			)
		]
	if ev.get("type") != "message":
		return None
	msg = ev.get("message") or {}
	text = zen2han((msg.get("text") or "").strip())
	if msg.get("type") == "text" and CODE_RE.match(text):
		return [link(uid, CODE_RE.match(text).group(1))]
	user = linked_user(uid)
	if not user:
		return [
			t(
				None,
				"Your LINE is not connected yet. On your personal page in the company system, press Connect LINE and send the 6-digit code shown there.",
			)
		]
	if msg.get("type") == "image":
		return [receive_receipt(user, msg.get("id"))]
	if msg.get("type") != "text":
		return [t(user, HELP)]
	word = text.lower()
	if word in IN_WORDS or word in OUT_WORDS:
		return [checkin(user, "IN" if word in IN_WORDS else "OUT")]
	if word in ("取消", "取り消し", "キャンセル"):
		return [cancel_receipt(user)]
	m = AMOUNT_RE.match(text)
	if m:
		return [fill_receipt(user, flt(m.group(1).replace(",", "")), m.group(2))]
	return [t(user, HELP)]


# --- Linking ---


@frappe.whitelist()
def issue_code():
	"""Issue a link code for the current user. Sending it in LINE ties the LINE account to this user."""
	user = frappe.session.user
	if user == "Guest":
		frappe.throw(_("Please log in"), frappe.PermissionError)
	if not cint(settings().enabled):
		frappe.throw(_("The LINE connection is not in use"))
	code = f"{secrets.randbelow(10**6):06d}"
	expires = add_to_date(now_datetime(), minutes=cint(settings().code_minutes) or 10)
	name = frappe.db.get_value(LINK, {"user": user})
	doc = frappe.get_doc(LINK, name) if name else frappe.new_doc(LINK)
	doc.update({"user": user, "code": code, "code_expires": expires})
	if doc.status != LINKED:
		doc.status = ISSUED
	doc.flags.ignore_permissions = True
	doc.save()
	return {"code": code, "expires": expires, "linked": doc.status == LINKED}


@frappe.whitelist()
def unlink():
	name = frappe.db.get_value(LINK, {"user": frappe.session.user})
	if name:
		frappe.db.set_value(LINK, name, {"status": UNLINKED, "line_user_id": None, "code": None})
	return True


@frappe.whitelist()
def my_status():
	row = frappe.db.get_value(LINK, {"user": frappe.session.user}, ["status", "linked_on"], as_dict=True)
	return {
		"enabled": cint(settings().enabled),
		"status": row.status if row else None,
		"linked_on": row.linked_on if row else None,
	}


def link(uid, code):
	row = frappe.db.get_value(
		LINK, {"code": code, "status": ("!=", UNLINKED)}, ["name", "user", "code_expires"], as_dict=True
	)
	if not row or get_datetime(row.code_expires) < now_datetime():
		return t(None, "The code is wrong or has expired. Issue a new code on the page.")
	other = frappe.db.get_value(LINK, {"line_user_id": uid, "name": ("!=", row.name)})
	if other:
		frappe.db.set_value(LINK, other, {"status": UNLINKED, "line_user_id": None})
	frappe.db.set_value(
		LINK,
		row.name,
		{
			"line_user_id": uid,
			"status": LINKED,
			"code": None,
			"code_expires": None,
			"linked_on": now_datetime(),
		},
	)
	name = frappe.db.get_value("User", row.user, "full_name") or row.user
	return t(row.user, "Connected to the account of {0}.", name) + "\n\n" + t(row.user, HELP)


# --- Clock-in and clock-out ---


def checkin(user, log_type):
	if not cint(settings().allow_checkin):
		return t(user, "Clock-in and clock-out are not accepted")
	if not frappe.db.exists("DocType", "Employee Checkin"):
		return t(user, "This site has no attendance (HRMS)")
	emp = employee_of(user)
	if not emp:
		return t(user, "You are not registered as an active employee, so you cannot clock in or out")
	now = now_datetime()
	doc = frappe.get_doc(
		{
			"doctype": "Employee Checkin",
			"employee": emp.name,
			"log_type": log_type,
			"time": now,
			"device_id": "LINE",
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	msg = "Clocked in at {0}" if log_type == "IN" else "Clocked out at {0}"
	return t(user, msg, frappe.utils.format_datetime(now, "HH:mm"))


# --- Expense claims ---


def receive_receipt(user, message_id):
	if not cint(settings().allow_expense):
		return t(user, "Expense claims are not accepted")
	if frappe.db.exists(RECEIPT, {"line_message_id": message_id}):
		return t(user, "This receipt has already been received")
	data, ctype = api.content(message_id, secret("channel_access_token"))
	ext = {"image/png": "png", "image/webp": "webp"}.get(ctype.split(";")[0], "jpg")
	emp = employee_of(user)
	doc = frappe.get_doc(
		{
			"doctype": RECEIPT,
			"user": user,
			"employee": emp.name if emp else None,
			"status": WAITING,
			"received_on": now_datetime(),
			"line_message_id": message_id,
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert()
	f = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{doc.name}.{ext}",
			"content": data,
			"is_private": 1,
			"attached_to_doctype": RECEIPT,
			"attached_to_name": doc.name,
			"attached_to_field": "photo",
		}
	)
	f.flags.ignore_permissions = True
	f.save()
	doc.db_set("photo", f.file_url)
	return t(
		user,
		"Received the receipt ({0}). Send the amount and what it was for, like 1200 タクシー代.",
		doc.name,
	)


def pending_receipt(user):
	return frappe.db.get_value(RECEIPT, {"user": user, "status": WAITING}, "name", order_by="creation desc")


def cancel_receipt(user):
	name = pending_receipt(user)
	if not name:
		return t(user, "No receipt waits for the amount")
	frappe.db.set_value(RECEIPT, name, "status", CANCELLED)
	return t(user, "Cancelled receipt {0}", name)


def fill_receipt(user, amount, description):
	name = pending_receipt(user)
	if not name:
		return t(user, "Send a photo of the receipt first")
	if amount <= 0:
		return t(user, "Send an amount of 1 yen or more")
	doc = frappe.get_doc(RECEIPT, name)
	doc.update({"amount": amount, "description": description[:140]})
	claim, error = make_expense_claim(doc)
	doc.update({"expense_claim": claim, "status": CLAIMED if claim else FAILED, "error": error})
	doc.flags.ignore_permissions = True
	doc.save()
	amount_text = frappe.utils.fmt_money(amount, currency="JPY")
	if claim:
		return t(
			user,
			"Made expense claim {0} as a draft ({1}, {2}). Check it and submit it.",
			claim,
			description,
			amount_text,
		)
	return t(
		user,
		"Received the amount and what it was for ({0}, {1}). The person in charge will make the expense claim.",
		description,
		amount_text,
	)


def make_expense_claim(receipt):
	"""Make a draft HRMS Expense Claim. If it cannot be made, return why (the receipt stays)."""
	if not frappe.db.exists("DocType", "Expense Claim"):
		return None, _("This site has no expense claims (HRMS)")
	emp = employee_of(receipt.user)
	if not emp:
		return None, _("Not registered as an active employee")
	expense_type = settings().expense_type
	if not expense_type:
		return None, _("The expense type for claims is not set in LINE Connect Settings")
	sp = frappe.db.savepoint("line_claim")
	try:
		claim = frappe.get_doc(
			{
				"doctype": "Expense Claim",
				"employee": emp.name,
				"company": emp.company,
				"expense_approver": emp.expense_approver,
				"posting_date": frappe.utils.today(),
				"expenses": [
					{
						"expense_date": get_datetime(receipt.received_on).date(),
						"expense_type": expense_type,
						"amount": receipt.amount,
						"sanctioned_amount": receipt.amount,
						"description": receipt.description,
					}
				],
			}
		)
		claim.flags.ignore_permissions = True
		claim.insert()
		if receipt.photo:
			frappe.get_doc(
				{
					"doctype": "File",
					"file_url": receipt.photo,
					"is_private": 1,
					"attached_to_doctype": "Expense Claim",
					"attached_to_name": claim.name,
				}
			).insert(ignore_permissions=True)
		return claim.name, None
	except Exception as e:
		frappe.db.rollback(save_point=sp)
		frappe.clear_messages()
		return None, str(e)[:500]


# --- Permissions: only one's own ---

STAFF = {"System Manager", "HR Manager", "HR User"}


def own_query(doctype):
	def q(user=None):
		user = user or frappe.session.user
		if STAFF & set(frappe.get_roles(user)):
			return ""
		return f"`tab{doctype}`.user = {frappe.db.escape(user)}"

	return q


link_query = own_query(LINK)
receipt_query = own_query(RECEIPT)


def own_permission(doc, ptype=None, user=None):
	user = user or frappe.session.user
	if STAFF & set(frappe.get_roles(user)):
		return True
	return doc.user == user and ptype in ("read", "print")
