# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Approval Action (稟議・承認の操作): the ringi and facility-booking actions as a document, for the AI agent.

The AI agent's tools are generic (create a draft, submit a document). Creating an Approval Action as a draft and
submitting it performs the same action as the button on the form, as the submitting user. The agent platform
classifies submitting as a finalizing action, so it runs only inside a /command skill and the user confirms it.

Actions: Approve, Send Back, Reject (the approver or their delegate); Apply, Withdraw (the applicant of a ringi);
Confirm Read (a circulation recipient of a decided ringi). Facility bookings take Approve and Reject only, posts on the
bulletin board Approve and Send Back only.
"""

import frappe
from frappe import _
from frappe.model.document import Document

from japan_workplace.rights import stored

RINGI_ONLY = ("Send Back", "Apply", "Withdraw", "Confirm Read")
NEEDS_REASON = ("Send Back", "Reject")


class ApprovalAction(Document):
	def validate(self):
		target = self.target()
		self.document_title = target.title
		if self.action in NEEDS_REASON and not (self.comment or "").strip():
			frappe.throw(_("Write the reason to send back or reject"))
		if self.reference_doctype == "Facility Booking" and self.action in RINGI_ONLY:
			frappe.throw(_("A facility booking can only be approved or rejected"))
		if self.reference_doctype == "Circulation" and self.action != "Confirm Read":
			frappe.throw(_("A circulation can only be confirmed as read"))
		if self.reference_doctype == "Bulletin Post" and self.action not in ("Approve", "Send Back"):
			frappe.throw(_("A post can only be approved or sent back"))
		self.check_can_act(target)

	def target(self):
		return frappe.get_doc(self.reference_doctype, self.reference_name)

	def check_can_act(self, target):
		user = frappe.session.user
		if self.reference_doctype == "Circulation":
			if not target.my_row(user, unread=True):
				frappe.throw(_("This circulation is not waiting for you"), frappe.PermissionError)
			return
		if self.reference_doctype == "Bulletin Post":
			return target.check_approver()
		if self.reference_doctype == "Facility Booking":
			from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import can_approve

			if target.docstatus != 1 or target.status != "Pending Approval" or not can_approve(target):
				frappe.throw(_("This facility booking is not waiting for your approval"), frappe.PermissionError)
			return
		if self.action in ("Approve", "Send Back", "Reject"):
			if not target.pending_rows_of(user):
				frappe.throw(_("This ringi is not waiting for your approval"), frappe.PermissionError)
		elif self.action in ("Apply", "Withdraw"):
			if user != target.applicant:
				frappe.throw(_("Only the applicant can apply or withdraw"), frappe.PermissionError)
			allowed = ("Draft", "Returned") if self.action == "Apply" else ("In Approval", "Returned")
			if target.status not in allowed:
				frappe.throw(_("Not allowed while the ringi is {0}").format(_(target.status, context="Ringi")))
		elif self.action == "Confirm Read":
			if not target.my_circulation_row(user):
				frappe.throw(_("This ringi is not circulating to you"), frappe.PermissionError)

	def on_submit(self):
		target = self.target()
		self.check_can_act(target)  # the state may have changed since the draft was made
		if self.reference_doctype == "Circulation":
			target.confirm_read(self.comment)
			result = _(frappe.db.get_value("Circulation", target.name, "status"), context="Circulation")
		elif self.reference_doctype == "Bulletin Post":
			if self.action == "Approve":
				target.approve()
			else:
				target.send_back(self.comment)
			result = _(frappe.db.get_value("Bulletin Post", target.name, "status"), context="Bulletin Post")
		elif self.reference_doctype == "Ringi":
			if self.action == "Apply":
				target.apply()
			elif self.action == "Withdraw":
				target.withdraw()
			elif self.action == "Confirm Read":
				target.confirm_read()
			else:
				target.act({"Approve": "Approved", "Send Back": "Returned", "Reject": "Rejected"}[self.action], self.comment)
			result = _(frappe.db.get_value("Ringi", target.name, "status"), context="Ringi")
		else:
			if self.action == "Approve":
				target.approve()
			else:
				target.reject(self.comment)
			result = _(frappe.db.get_value("Facility Booking", target.name, "status"), context="Facility Booking")
		self.db_set("result", result)

	def before_cancel(self):
		frappe.throw(_("An approval action cannot be cancelled. Ask the applicant to apply again if needed."))


# Permissions ----------------------------------------------------------------
# Own documents only. A rule of the DocType roles ("if owner") would do, but the AI agent checks the right on the
# DocType before it opens the document, and an if-owner right reads as "no" there.


def has_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	return doc.is_new() or user in (stored(doc, "owner").owner, "Administrator") or "System Manager" in frappe.get_roles(user)


def get_permission_query_conditions(user=None):
	user = user or frappe.session.user
	if user == "Administrator" or "System Manager" in frappe.get_roles(user):
		return ""
	return f"`tabApproval Action`.owner = {frappe.db.escape(user)}"
