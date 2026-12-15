# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Acting on what waits for me from the personal page, without opening the form: on a phone above all.

The task is read and acted on through the same functions as the forms, so that what may be done and who may do it are
decided in one place. Only what needs no more than a yes, a no and a comment is done here; anything else opens the form.
"""

import frappe
from frappe import _
from frappe.utils import cint
from frappe.utils.html_utils import sanitize_html

from japan_workplace.ringi.report.my_approval_tasks.my_approval_tasks import waiting_tasks
from japan_workplace.schedule.api import _check_role
from japan_workplace.workplace_portal import home

APPROVE, SEND_BACK, REJECT, READ = "approve", "send_back", "reject", "read"
NEEDS_REASON = {SEND_BACK, REJECT}


def _ringi(name, action, comment, seen):
	from japan_workplace.ringi.doctype.ringi import ringi

	if action == READ:
		return ringi.confirm_read(name)
	return {APPROVE: ringi.approve, SEND_BACK: ringi.send_back, REJECT: ringi.reject}[action](name, comment)


def _booking(name, action, comment, seen):
	from japan_workplace.facility_booking.doctype.facility_booking import facility_booking

	if action == APPROVE:
		return facility_booking.approve_booking(name)
	return facility_booking.reject_booking(name, comment)


def _post(name, action, comment, seen):
	from japan_workplace.bulletin.doctype.bulletin_post import bulletin_post

	if action == APPROVE:
		return bulletin_post.approve(name, seen)
	return bulletin_post.send_back(name, comment)


def _circulation(name, action, comment, seen):
	from japan_workplace.circulation.doctype.circulation import circulation

	return circulation.confirm_read(name, comment)


HANDLERS = {
	"Ringi": (_ringi, {APPROVE, SEND_BACK, REJECT, READ}),
	"Facility Booking": (_booking, {APPROVE, REJECT}),
	"Bulletin Post": (_post, {APPROVE, SEND_BACK}),
	"Circulation": (_circulation, {READ}),
}


def _waiting(user, doctype, name):
	return next((t for t in waiting_tasks(user) if t["document_type"] == doctype and t["document"] == name), None)


def actions_for(task):
	"""What the person can do with a task on the phone."""
	if task["document_type"] == "Circulation" or task["task"] == _("To read (circulation)"):
		return [READ]
	return {"Ringi": [APPROVE, SEND_BACK, REJECT], "Facility Booking": [APPROVE, REJECT], "Bulletin Post": [APPROVE, SEND_BACK]}.get(
		task["document_type"], []
	)


def _row(task):
	return {**home._task(task), "actions": actions_for(task)}


def _clean(html):
	return sanitize_html(html or "")


@frappe.whitelist()
def get_task(doctype: str, name: str):
	"""What the person needs to decide: the task must be one that waits for them."""
	_check_role()
	task = _waiting(frappe.session.user, doctype, name)
	if not task:
		frappe.throw(_("This is not waiting for you any more"), frappe.PermissionError)
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	out = {**_row(task), "modified": str(doc.modified), "desk_url": f"/desk/{frappe.scrub(doctype).replace('_', '-')}/{name}"}
	if doctype == "Ringi":
		out.update(
			ringi_type=doc.ringi_type,
			amount=frappe.format_value(doc.amount, {"fieldtype": "Currency", "options": doc.currency}) if doc.amount else None,
			body=_clean(doc.description),
			# The route of this round: one sent back and applied again starts a new round
			steps=[
				{"step": cint(r.step_no), "type": _(r.step_type), "approver": r.approver_name or r.approver, "status": _(r.status, context="Ringi Step"), "comment": r.comment}
				for r in doc.steps
				if cint(r.round) == cint(doc.current_round)
			],
		)
	elif doctype == "Facility Booking":
		out.update(
			facility=doc.facility,
			when=f"{frappe.format_value(doc.from_datetime, {'fieldtype': 'Datetime'})} – {frappe.format_value(doc.to_datetime, {'fieldtype': 'Datetime'})}",
			body=_clean(frappe.utils.escape_html(doc.notes or "")),
		)
	elif doctype == "Bulletin Post":
		out.update(category=doc.category, body=_clean(doc.content))
	elif doctype == "Circulation":
		out.update(due_date=frappe.format_value(doc.due_date, {"fieldtype": "Date"}) if doc.due_date else None, body=_clean(doc.content))
		if doc.questions:  # a survey is answered in its form
			out["actions"] = []
	out["attachments"] = frappe.get_all(
		"File", filters={"attached_to_doctype": doctype, "attached_to_name": name}, fields=["file_name", "file_url"], order_by="creation asc"
	)
	return out


@frappe.whitelist(methods=["POST"])
def act(doctype: str, name: str, action: str, comment: str | None = None, seen: str | None = None):
	"""Approve, send back, reject or confirm having read it, through the function the form uses."""
	_check_role()
	handler, allowed = HANDLERS.get(doctype, (None, set()))
	if action not in allowed:
		frappe.throw(_("This cannot be done here"))
	task = _waiting(frappe.session.user, doctype, name)
	if not task or action not in actions_for(task):
		frappe.throw(_("This is not waiting for you any more"), frappe.PermissionError)
	if action in NEEDS_REASON and not (comment or "").strip():
		frappe.throw(_("Write the reason"))
	handler(name, action, (comment or "").strip() or None, seen)
	return {"done": True}
