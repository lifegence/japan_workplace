# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""自分の承認タスク: what waits for me — ringis to approve (also as a delegate) or to read, facility bookings and
posts on the bulletin board to approve (also as a delegate) — and what I asked for that is still open.

Also the view the AI agent uses to answer "what do I have to approve?" (run_report).
"""

import frappe
from frappe import _
from frappe.utils import cint, nowdate

from japan_workplace.bulletin.doctype.bulletin_category.bulletin_category import approvers_of
from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import acting_on_behalf_of, get_approvers
from japan_workplace.person_name import full_name
from japan_workplace.ringi.doctype.ringi.ringi import delegates_of

MANAGERS = {"Ringi Manager", "Facility Manager", "System Manager"}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	user = frappe.session.user
	if filters.get("user") and filters.user != user:
		if not set(frappe.get_roles()) & MANAGERS:
			frappe.throw(_("You can see only your own tasks"), frappe.PermissionError)
		user = filters.user
	columns = [
		{"fieldname": "task", "label": _("Task"), "fieldtype": "Data", "width": 150},
		{"fieldname": "document_type", "label": _("Type"), "fieldtype": "Link", "options": "DocType", "width": 110},
		{"fieldname": "document", "label": _("Document"), "fieldtype": "Dynamic Link", "options": "document_type", "width": 160},
		{"fieldname": "title", "label": _("Subject"), "fieldtype": "Data", "width": 230},
		{"fieldname": "current_step", "label": _("Current Step"), "fieldtype": "Data", "width": 200},
		{"fieldname": "requested_by", "label": _("Requested By"), "fieldtype": "Data", "width": 120},
		{"fieldname": "amount", "label": _("Amount"), "fieldtype": "Currency", "width": 110},
		{"fieldname": "date", "label": _("Date"), "fieldtype": "Datetime", "width": 150},
	]
	return columns, waiting_tasks(user) + my_requests(user)


def waiting_tasks(user):
	"""What waits for the user. The home page shows the same rows, so that its count and this report agree."""
	stood_in = frappe.get_all(
		"Approval Delegation",
		filters={"delegate": user, "disabled": 0, "from_date": ("<=", nowdate()), "to_date": (">=", nowdate())},
		fields=["user", "ringi_type"],
	)
	rows = ringi_tasks(user, [d.user for d in stood_in]) + booking_tasks(user, [d.user for d in stood_in if not d.ringi_type])
	return rows + bulletin_tasks(user) + circulation_tasks(user)


def my_requests(user):
	"""What the user asked for and is not settled: their open ringis, and the bookings and posts waiting for approval."""
	ringis = frappe.get_all(
		"Ringi", filters={"applicant": user, "status": ("in", ["Draft", "In Approval", "Returned"])}, pluck="name", order_by="modified desc"
	)
	rows = [ringi_row(frappe.get_doc("Ringi", name), _("My ringi")) for name in ringis]
	for b in frappe.get_all("Facility Booking", filters={"docstatus": 1, "status": "Pending Approval", "booked_by": user}, order_by="from_datetime asc"):
		doc = frappe.get_doc("Facility Booking", b.name)
		rows.append(
			request_row(doc, _("My booking"), f"{doc.title}（{doc.facility}）", get_approvers(doc.get_facility()) - {user}, user, doc.from_datetime)
		)
	for p in frappe.get_all("Bulletin Post", filters={"status": "Pending Approval", "sender": user}, order_by="modified asc"):
		doc = frappe.get_doc("Bulletin Post", p.name)
		rows.append(request_row(doc, _("My post"), f"{doc.title}（{doc.category}）", doc.approvers(), user, doc.modified))
	return rows


def request_row(doc, task, title, approvers, user, date):
	names = sorted(full_name(u) for u in approvers)
	who = "・".join(names[:3]) + (" " + _("and {0} others").format(len(names) - 3) if len(names) > 3 else "")
	return {
		"task": task,
		"document_type": doc.doctype,
		"document": doc.name,
		"title": title,
		"current_step": f"{_('Approval')}：{who}" if who else _("Approval"),
		"requested_by": full_name(user),
		"amount": None,
		"date": date,
	}


def ringi_tasks(user, stood_in):
	candidates = set(frappe.get_all("Ringi Step", filters={"parenttype": "Ringi", "status": "Pending", "approver": user}, pluck="parent"))
	if stood_in:
		candidates.update(
			frappe.get_all("Ringi Step", filters={"parenttype": "Ringi", "status": "Pending", "approver": ("in", stood_in)}, pluck="parent")
		)
	rows = []
	for name in sorted(candidates):
		doc = frappe.get_doc("Ringi", name)
		if doc.status == "In Approval":
			pending = [r for r in doc.current_group() if r.status == "Pending"]
			if any(r.approver == user for r in pending):
				rows.append(ringi_row(doc, _("To approve")))
			elif any(user in delegates_of(r.approver, doc.ringi_type, exclude=doc.applicant) for r in pending):
				rows.append(ringi_row(doc, _("To approve (delegate)")))
		elif doc.status == "Decided" and any(r.approver == user and r.status == "Pending" for r in doc.circulation_rows()):
			rows.append(ringi_row(doc, _("To read (circulation)")))
	return rows


def booking_tasks(user, stood_in):
	rows = []
	for b in frappe.get_all(
		"Facility Booking",
		filters={"docstatus": 1, "status": "Pending Approval"},
		fields=["name", "facility", "title", "from_datetime", "booked_by"],
		order_by="from_datetime asc",
	):
		if b.booked_by == user:
			continue
		doc = frappe.get_doc("Facility Booking", b.name)
		approvers = get_approvers(doc.get_facility())
		if user in approvers:
			task = _("To approve")
		elif (set(stood_in) & approvers) and acting_on_behalf_of(doc, user):
			task = _("To approve (delegate)")
		else:
			continue
		rows.append(
			{
				"task": task,
				"document_type": "Facility Booking",
				"document": b.name,
				"title": f"{b.title}（{b.facility}）",
				"current_step": _("Approval"),
				"requested_by": full_name(b.booked_by),
				"amount": None,
				"date": b.from_datetime,
			}
		)
	return rows


def bulletin_tasks(user):
	rows = []
	for name in frappe.get_all("Bulletin Post", filters={"status": "Pending Approval", "sender": ("!=", user)}, pluck="name", order_by="modified asc"):
		doc = frappe.get_doc("Bulletin Post", name)
		if user not in doc.approvers():
			continue
		category = doc.get_category()
		own = user == category.approver or (category.approver_role and category.approver_role in frappe.get_roles(user))
		own = own or user not in approvers_of(category, doc.sender)  # a manager asked because there is no one else
		rows.append(
			{
				"task": _("To approve") if own else _("To approve (delegate)"),
				"document_type": "Bulletin Post",
				"document": name,
				"title": f"{doc.title}（{doc.category}）",
				"current_step": _("Approval"),
				"requested_by": doc.sender_name,
				"amount": None,
				"date": doc.modified,
			}
		)
	return rows


def circulation_tasks(user):
	names = frappe.get_all(
		"Circulation Recipient", filters={"parenttype": "Circulation", "user": user, "status": "Unread"}, pluck="parent"
	)
	rows = []
	for c in frappe.get_all(
		"Circulation",
		filters={"name": ("in", names or [""]), "docstatus": 1, "status": "Circulating"},
		fields=["name", "title", "sender", "due_date", "creation"],
		order_by="creation asc",
	):
		rows.append(
			{
				"task": _("To read (circulation)"),
				"document_type": "Circulation",
				"document": c.name,
				"title": c.title,
				"current_step": _("Read By {0}").format(frappe.format_value(c.due_date, {"fieldtype": "Date"})) if c.due_date else "",
				"requested_by": full_name(c.sender),
				"amount": None,
				"date": c.creation,
			}
		)
	return rows


def ringi_row(doc, task):
	group = doc.current_group()
	current = ""
	if group:
		current = f"{cint(group[0].step_no)} {_(group[0].step_type)}：" + "・".join(
			r.approver_name or r.approver for r in group if r.status == "Pending"
		)
	return {
		"task": task,
		"document_type": "Ringi",
		"document": doc.name,
		"title": doc.title,
		"current_step": current or _(doc.status, context="Ringi"),
		"requested_by": doc.applicant_name or doc.applicant,
		"amount": doc.amount,
		"date": doc.applied_on,
	}
