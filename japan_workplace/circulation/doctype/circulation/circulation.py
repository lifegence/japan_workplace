# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Circulation (回覧): a notice sent to chosen people who each confirm they have read it.

- The sender writes it as a draft and picks recipients (one by one, everyone with a role, or a department).
- Submitting starts it: each recipient gets a ToDo (and a Raven message when enabled).
- A recipient presses "Confirm Read" (with an optional comment). When everyone has read it, it is Completed and
  the sender is told. On the "Read By" day, the recipients who have not read it are reminded once.
- Recipients and the sender can read it; others cannot. Cancelling stops it.

With questions it is a survey (アンケート): each recipient answers instead of only confirming, the sender sees the
results (counted per choice; who answered what only when it is not anonymous) and can remind those who have not
answered at any time.

Ringi decisions have their own circulation (Ringi Step of type Circulation); this is for everything else.
For a company-wide notice without confirmation, use the bulletin board (Bulletin Post).
"""

import frappe
from frappe import _
from frappe.desk.form import assign_to
from frappe.desk.form.assign_to import close_all_assignments
from frappe.model.document import Document
from frappe.utils import cstr, getdate, now_datetime, today

from japan_workplace import notify
from japan_workplace.person_name import full_name
from japan_workplace.rights import stored

MANAGER_ROLES = {"System Manager"}


class Circulation(Document):
	def onload(self):
		self.set_onload("my_unread", bool(self.my_row(frappe.session.user, unread=True)))
		self.set_onload("may_cancel", self.docstatus == 1 and has_permission(self, "cancel"))
		self.set_onload("is_sender", self.is_sender(frappe.session.user))

	def before_insert(self):
		self.sender = frappe.session.user
		self.status = "Draft"

	def validate(self):
		if not self.is_new():
			self.sender = stored(self, "sender").sender
		elif not self.sender:
			self.sender = frappe.session.user
		self.sender_name = full_name(self.sender)  # fetched before this runs, when there was no sender yet
		if self.docstatus == 0:
			self.add_from_role_and_department()
			self.status = "Draft"
		seen = set()
		for row in self.recipients:
			if row.user in seen:
				frappe.throw(_("Row {0}: {1} is listed more than once").format(row.idx, row.user))
			seen.add(row.user)
		self.check_questions()
		self.recipient_count = len(self.recipients)
		self.read_count = sum(1 for r in self.recipients if r.status == "Read")

	def add_from_role_and_department(self):
		users = []
		if self.add_role:
			users += frappe.get_all(
				"Has Role", filters={"role": self.add_role, "parenttype": "User"}, pluck="parent"
			)
		if self.add_department:
			users += [
				u
				for u in frappe.get_all(
					"Employee",
					filters={"department": self.add_department, "status": "Active"},
					pluck="user_id",
				)
				if u
			]
		present = {r.user for r in self.recipients}
		for user in users:
			if user in present or user in ("Administrator", "Guest", self.sender):
				continue
			if frappe.db.get_value("User", user, ["enabled", "user_type"], as_dict=True) != {
				"enabled": 1,
				"user_type": "System User",
			}:
				continue
			self.append("recipients", {"user": user, "status": "Unread"})
			present.add(user)
		self.add_role = None
		self.add_department = None

	def check_questions(self):
		for q in self.questions:
			q.question = cstr(q.question).strip()
			if q.answer_type == "Free Text":
				q.choices = None
				continue
			choices = choices_of(q)
			if len(choices) < 2:
				frappe.throw(_("Question {0}: write at least two choices, one per line").format(q.idx))
			if len(set(choices)) != len(choices):
				frappe.throw(_("Question {0}: a choice is written twice").format(q.idx))
			q.choices = "\n".join(choices)

	def is_sender(self, user):
		return user == self.sender or bool(set(frappe.get_roles(user)) & MANAGER_ROLES)

	def before_submit(self):
		if not self.recipients:
			frappe.throw(_("Add at least one recipient"))
		self.status = "Circulating"
		for r in self.recipients:
			r.status, r.read_on, r.comment = "Unread", None, None
		self.read_count = 0

	def on_submit(self):
		users = [r.user for r in self.recipients]
		assign_to._add(
			{"doctype": self.doctype, "name": self.name, "assign_to": users, "description": self.task_text()},
			ignore_permissions=True,
		)
		notify.send_raven(users, self.task_message(), self)

	def task_message(self):
		return "Answer the survey: {0}" if self.questions else "Read the circulation: {0}"

	def task_text(self):
		return _(self.task_message()).format(self.title)

	def on_cancel(self):
		self.db_set("status", "Cancelled")
		close_all_assignments(self.doctype, self.name, ignore_permissions=True)

	def on_trash(self):
		if self.docstatus == 1:
			frappe.throw(_("Cancel the circulation before deleting it"))

	def my_row(self, user, unread=False):
		if self.docstatus != 1 or self.status != "Circulating" and unread:
			return None
		return next(
			(r for r in self.recipients if r.user == user and (not unread or r.status == "Unread")), None
		)

	def confirm_read(self, comment=None, answers=None):
		row = self.my_row(frappe.session.user, unread=True)
		if not row:
			frappe.throw(_("This circulation is not waiting for you"), frappe.PermissionError)
		if self.questions and answers is None:
			frappe.throw(_("Answer the questions in the circulation"))
		if self.questions:
			frappe.get_doc(
				{
					"doctype": "Circulation Answer",
					"circulation": self.name,
					"respondent": None if self.anonymous else row.user,
					"answers": frappe.as_json(self.checked_answers(answers)),
				}
			).insert(ignore_permissions=True)
		elif answers:
			frappe.throw(_("This circulation has no questions"))
		row.db_set({"status": "Read", "read_on": now_datetime(), "comment": comment})
		frappe.db.set_value(
			"ToDo",
			{
				"reference_type": self.doctype,
				"reference_name": self.name,
				"allocated_to": row.user,
				"status": "Open",
			},
			"status",
			"Closed",
		)
		self.reload()
		read = sum(1 for r in self.recipients if r.status == "Read")
		self.db_set("read_count", read)
		if read == len(self.recipients):
			self.db_set("status", "Completed")
			notify.notify_user(self, self.sender, "Everyone has read your circulation: {0}")

	def add_recipients(self, users):
		if self.docstatus != 1 or self.status != "Circulating":
			frappe.throw(_("Recipients can be added only while it is circulating"))
		if frappe.session.user != self.sender and not set(frappe.get_roles()) & MANAGER_ROLES:
			frappe.throw(_("Only the sender can add recipients"), frappe.PermissionError)
		present = {r.user for r in self.recipients}
		added = []
		for user in users:
			if user in present or user == self.sender or not frappe.db.get_value("User", user, "enabled"):
				continue
			row = self.append("recipients", {"user": user, "status": "Unread"})
			row.db_insert()
			added.append(user)
		if added:
			self.db_set("recipient_count", len(self.recipients))
			assign_to._add(
				{
					"doctype": self.doctype,
					"name": self.name,
					"assign_to": added,
					"description": self.task_text(),
				},
				ignore_permissions=True,
			)
			notify.send_raven(added, self.task_message(), self)
		return added

	def checked_answers(self, answers):
		"""{question idx: answer} as given -> [{question, answer}] in the order of the questions, checked."""
		answers = frappe.parse_json(answers) if isinstance(answers, str) else (answers or {})
		answers = {str(k): v for k, v in answers.items()}
		out = []
		for q in self.questions:
			value = answers.get(str(q.idx))
			if q.answer_type == "Multiple Choice":
				value = [v for v in (value or []) if v]
				if any(v not in choices_of(q) for v in value):
					frappe.throw(_("Question {0}: choose from the choices").format(q.idx))
			elif q.answer_type == "Single Choice":
				value = value or None
				if value and value not in choices_of(q):
					frappe.throw(_("Question {0}: choose from the choices").format(q.idx))
			else:
				value = cstr(value).strip()[:2000] or None
			if q.required and not value:
				frappe.throw(_("Question {0} needs an answer").format(q.idx))
			out.append({"question": q.idx, "answer": value})
		return out

	def remind_unanswered(self):
		"""The sender reminds those who have not read (answered) it yet, now."""
		if not self.is_sender(frappe.session.user):
			frappe.throw(_("Only the sender can remind"), frappe.PermissionError)
		if self.docstatus != 1 or self.status != "Circulating":
			frappe.throw(_("It is not circulating"))
		users = [r.user for r in self.recipients if r.status == "Unread"]
		message = (
			"Reminder: please answer the survey: {0}"
			if self.questions
			else "Reminder: please read the circulation: {0}"
		)
		for user in users:
			notify.notify_user(self, user, message, force=True)
		self.db_set("last_reminded", now_datetime())
		return len(users)

	def results(self):
		"""Per question: the count of each choice, or the written answers. Only for the sender."""
		if not self.is_sender(frappe.session.user):
			frappe.throw(_("Only the sender can see the results"), frappe.PermissionError)
		rows = frappe.get_all(
			"Circulation Answer",
			filters={"circulation": self.name},
			fields=["respondent", "answers"],
			order_by="creation asc",
		)
		names = {r.user: r.user_name or r.user for r in self.recipients}
		questions = []
		for q in self.questions:
			given = [
				(names.get(r.respondent) if r.respondent else None, a["answer"])
				for r in rows
				for a in frappe.parse_json(r.answers) or []
				if a["question"] == q.idx and a["answer"]
			]
			item = {
				"idx": q.idx,
				"question": q.question,
				"answer_type": q.answer_type,
				"answered": len(given),
			}
			if q.answer_type == "Free Text":
				item["texts"] = [{"by": by, "text": v} for by, v in given]
			else:
				counts = dict.fromkeys(choices_of(q), 0)
				for _by, v in given:
					for choice in v if isinstance(v, list) else [v]:
						counts[choice] = counts.get(choice, 0) + 1
				item["counts"] = [{"choice": c, "count": n} for c, n in counts.items()]
				if not self.anonymous:
					item["by_choice"] = {
						c: [by for by, v in given if c in (v if isinstance(v, list) else [v])] for c in counts
					}
			questions.append(item)
		return {
			"anonymous": bool(self.anonymous),
			"answered": len(rows),
			"recipients": len(self.recipients),
			"unanswered": [r.user_name or r.user for r in self.recipients if r.status == "Unread"],
			"questions": questions,
		}


def choices_of(q):
	return [c.strip() for c in cstr(q.choices).splitlines() if c.strip()]


def remind_due():
	"""Daily: on (or after) the Read By day, remind the recipients who have not read it, once."""
	# Frappe reads an empty date as the year 1 when it compares, so those without a Read By day have to be left out.
	due = [
		["docstatus", "=", 1],
		["status", "=", "Circulating"],
		["reminded", "=", 0],
		["due_date", "is", "set"],
		["due_date", "<=", today()],
	]
	for name in frappe.get_all("Circulation", filters=due, pluck="name"):
		doc = frappe.get_doc("Circulation", name)
		for r in doc.recipients:
			if r.status == "Unread":
				message = (
					"Reminder: please answer the survey: {0}"
					if doc.questions
					else "Reminder: please read the circulation: {0}"
				)
				notify.notify_user(doc, r.user, message, force=True)
		doc.db_set("reminded", 1)


# Permissions ----------------------------------------------------------------


def has_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	if set(frappe.get_roles(user)) & MANAGER_ROLES:
		return True
	if not doc.get("name") or (hasattr(doc, "is_new") and doc.is_new()):
		return True
	if user in stored(doc, "sender", "owner").values():
		return True
	if ptype in ("read", "print", None):
		return any(r.user == user for r in doc.get("recipients") or []) and doc.get("docstatus") == 1
	return False


def get_permission_query_conditions(user=None):
	user = user or frappe.session.user
	if set(frappe.get_roles(user)) & MANAGER_ROLES:
		return ""
	u = frappe.db.escape(user)
	return (
		f"(`tabCirculation`.sender = {u} or `tabCirculation`.owner = {u} or (`tabCirculation`.docstatus = 1 and exists "
		f"(select 1 from `tabCirculation Recipient` r where r.parent = `tabCirculation`.name and r.user = {u})))"
	)


@frappe.whitelist()
def confirm_read(name: str, comment: str | None = None, answers: str | dict | None = None):
	doc = frappe.get_doc("Circulation", name)
	doc.check_permission("read")
	doc.confirm_read(comment, answers)


@frappe.whitelist()
def get_results(name: str):
	doc = frappe.get_doc("Circulation", name)
	doc.check_permission("read")
	return doc.results()


@frappe.whitelist(methods=["POST"])
def remind(name: str):
	doc = frappe.get_doc("Circulation", name)
	doc.check_permission("read")
	return doc.remind_unanswered()


@frappe.whitelist()
def add_recipients(name: str, users: str | list):
	if isinstance(users, str):
		users = (
			frappe.parse_json(users)
			if users.strip().startswith("[")
			else [u.strip() for u in users.split(",") if u.strip()]
		)
	doc = frappe.get_doc("Circulation", name)
	doc.check_permission("read")
	return doc.add_recipients(users)
