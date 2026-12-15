# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Bulletin Post (掲示): a notice for everyone or for chosen companies, departments, roles and people.

Draft -> (Pending Approval) -> Scheduled -> Published -> Closed. The status changes only through the methods here
(publish, withdraw, approve, send_back, close) and the 5-minute job; a status sent with a save is ignored. Who can read
the post is in `audience.py`, telling them is in `delivery.py`.

It is not submittable: small corrections after publishing are normal, and are kept in the version history. What was
changed before publishing is not, because the readers can open that history.
"""

import frappe
from frappe import _
from frappe.desk.form import assign_to
from frappe.desk.form.assign_to import close_all_assignments
from frappe.model.document import Document
from frappe.utils import cint, get_datetime, getdate, now_datetime, strip_html_tags, today

from japan_workplace import notify
from japan_workplace.bulletin import delivery
from japan_workplace.bulletin.audience import EVERYONE_ROLES, has_permission, is_current, is_released
from japan_workplace.bulletin.doctype.bulletin_category.bulletin_category import (
	approvers_of,
	can_post,
	is_manager,
)
from japan_workplace.org import department_choices
from japan_workplace.person_name import full_name

# Set by the methods below only.
PROTECTED = (
	"status",
	"sender",
	"approved_by",
	"approved_on",
	"return_reason",
	"first_published_on",
	"notify_since",
	"notify_kind",
	"notify_done",
	"reminded_on",
)


class BulletinPost(Document):
	def onload(self):
		user = frappe.session.user
		sender = user == self.sender or is_manager(user)
		self.set_onload("can_manage", sender)
		self.set_onload("can_write", has_permission(self, "write", user))
		self.set_onload("can_approve", self.can_approve(user))
		self.set_onload("requires_approval", bool(self.get_category().requires_approval))
		self.set_onload("is_current", is_current(self))

	def get_category(self):
		return frappe.get_cached_doc("Bulletin Category", self.category)

	def _validate_links(self):
		# Before the links are checked, so that a name ("営業部", "鈴木 花子") can be given, as the AI agent does.
		self.name_the_audience()
		super()._validate_links()

	def validate(self):
		if self.flags.transition:
			self.flags.ignore_version = True
			return
		before = self.get_doc_before_save()
		if before:
			for field in PROTECTED:
				self.set(field, before.get(field))
		else:
			self.update({field: None for field in PROTECTED})
			self.update({"status": "Draft", "sender": frappe.session.user, "notify_done": 1})
		self.sender_name = full_name(self.sender)
		self.check_category(before)
		self.set_sender_department()
		self.check_dates(before)
		self.search_text = f"{self.title}\n{strip_html_tags(self.content or '')}"
		if before and before.approved_by and self.audience_of() != self.audience_of(before) and not is_manager():
			frappe.throw(_("The audience was approved with the post. Close it and publish it again to change who can read it"))
		if not is_released(before or self):
			self.flags.ignore_version = True

	def name_the_audience(self):
		if self.audience_scope != "Chosen":
			self.audience = []
			return
		from japan_workplace.schedule.names import resolve_department, resolve_people

		seen, rows = set(), []
		for row in self.audience:
			if row.audience and not frappe.db.exists(row.audience_type, row.audience):
				if row.audience_type == "User":
					row.audience = resolve_people([row.audience])[0]
				elif row.audience_type == "Department":
					row.audience = resolve_department(row.audience)
			if row.audience_type == "Role" and row.audience in EVERYONE_ROLES:
				frappe.throw(_("Everyone has the role {0}. Choose Everyone as the audience instead").format(_(row.audience)))
			if (row.audience_type, row.audience) in seen:
				continue
			seen.add((row.audience_type, row.audience))
			row.label = label_of(row.audience_type, row.audience)
			rows.append(row)
		self.set("audience", rows)

	def audience_of(self, doc=None):
		doc = doc or self
		return doc.audience_scope, {(r.audience_type, r.audience, cint(r.include_sub) if r.audience_type == "Department" else 0) for r in doc.audience}

	def check_category(self, before):
		if before and before.category == self.category:
			return
		if before and before.status != "Draft":
			frappe.throw(_("The category can be changed only in a draft"))
		category = self.get_category()
		if category.disabled:
			frappe.throw(_("Category {0} is disabled").format(frappe.bold(self.category)))
		if not can_post(category):
			frappe.throw(_("You cannot post in {0}").format(frappe.bold(self.category)), frappe.PermissionError)

	def set_sender_department(self):
		choices = department_choices(frappe.db.get_value("Employee", {"user_id": self.sender, "status": "Active"}))
		if not self.is_new() and not self.has_value_changed("sender_department"):
			return  # stays as it was, even after a transfer
		if self.sender_department and self.sender_department not in choices and not is_manager():
			frappe.throw(_("Department {0} is neither your department nor one of your concurrent posts").format(self.sender_department))
		if not self.sender_department and choices:
			self.sender_department = choices[0]

	def check_dates(self, before):
		if before and before.status in ("Published", "Closed") and get_datetime(self.publish_on) != get_datetime(before.publish_on):
			frappe.throw(_("The post is already published. Its publishing time cannot be changed"))
		if not before or self.has_value_changed("expires_on"):
			self.check_not_over()
		if before and before.status == "Scheduled" and not self.publish_on:
			frappe.throw(_("Set when to publish it, or withdraw it"))

	def on_update(self):
		if self.flags.transition:
			return
		before = self.get_doc_before_save()
		if before and before.status == "Scheduled" and is_released(self):
			self.go_live()  # the time was moved to now or earlier
		if before and before.status in ("Published", "Closed") and self.approved_by and (
			self.title != before.title or self.content != before.content
		):
			notify.notify_user(self, self.approved_by, "A post you approved was changed: {0}")

	def on_trash(self):
		if self.first_published_on and not is_manager():
			frappe.throw(_("A post that was published cannot be deleted. Close it instead"))
		close_all_assignments(self.doctype, self.name, ignore_permissions=True)
		frappe.db.delete("Bulletin Read Log", {"post": self.name})

	# What its sender does ------------------------------------------------------

	def check_sender(self):
		if frappe.session.user != self.sender and not is_manager():
			frappe.throw(_("Only the sender can do this"), frappe.PermissionError)

	def change(self, **values):
		self.update(values)
		self.flags.transition = True
		self.save(ignore_permissions=True)
		self.flags.transition = False

	def publish(self):
		"""Publish, or ask for the approval that the category needs."""
		self.check_sender()
		if self.status not in ("Draft", "Closed"):
			frappe.throw(_("Not allowed while the post is {0}").format(_(self.status, context="Bulletin Post")))
		category = self.get_category()
		if category.disabled:
			frappe.throw(_("Category {0} is disabled").format(frappe.bold(self.category)))
		if not can_post(category, self.sender):
			frappe.throw(_("{0} cannot post in {1}").format(self.sender_name, self.category), frappe.PermissionError)
		if not self.audience_scope or (self.audience_scope == "Chosen" and not self.audience):
			frappe.throw(_("Choose who can read it"))
		if self.status == "Closed":
			self.publish_on = None  # out again from now
		self.check_not_over()
		if not category.requires_approval:
			self.release()
			return
		if not self.approvers():
			frappe.throw(_("No one can approve posts in {0} other than their sender. Ask an administrator to set an approver").format(self.category))
		self.change(status="Pending Approval", return_reason=None, approved_by=None, approved_on=None)
		self.ask_approvers()

	def check_not_over(self):
		if self.expires_on and getdate(self.expires_on) < max(getdate(self.publish_on), getdate()):
			frappe.throw(_("Show Until must be today or later, and not before the post is published"))

	def release(self, **values):
		now = now_datetime()
		later = bool(self.publish_on) and get_datetime(self.publish_on) > now
		self.change(status="Scheduled", publish_on=self.publish_on if later else now, return_reason=None, **values)
		if not later:
			self.go_live()

	def go_live(self):
		"""Scheduled -> Published. Called when it is published at once, when its time is moved, and by the 5-minute job."""
		self.db_set({"status": "Published", "first_published_on": self.first_published_on or self.publish_on})
		if self.notify_on_publish:
			delivery.start(self, "Published")

	def withdraw(self):
		"""Back to a draft, while the audience has not seen it."""
		self.check_sender()
		if self.status == "Pending Approval" or (self.status == "Scheduled" and not is_released(self)):
			self.change(status="Draft", approved_by=None, approved_on=None)
			close_all_assignments(self.doctype, self.name, ignore_permissions=True)
		else:
			frappe.throw(_("Not allowed while the post is {0}").format(_(self.status, context="Bulletin Post")))

	def close(self):
		self.check_sender()
		if not is_released(self) or self.status == "Closed":
			frappe.throw(_("Not allowed while the post is {0}").format(_(self.status, context="Bulletin Post")))
		# approved_by stays: the person who approved it can still read what they approved.
		self.change(status="Closed", notify_done=1, first_published_on=self.first_published_on or self.publish_on)

	def mark_unread(self, tell=False):
		"""After a larger change: everyone has it as unread again."""
		self.check_sender()
		if not is_current(self):
			frappe.throw(_("Not allowed while the post is {0}").format(_(self.status, context="Bulletin Post")))
		frappe.db.set_value("Bulletin Read Log", {"post": self.name}, "first_read_on", None)
		if tell:
			delivery.start(self, "Published")

	def remind(self):
		"""Tell those who have not read it, at most once a day."""
		self.check_sender()
		if not is_current(self):
			frappe.throw(_("Not allowed while the post is {0}").format(_(self.status, context="Bulletin Post")))
		if self.reminded_on and getdate(self.reminded_on) >= getdate():
			frappe.throw(_("They were already reminded today"))
		count = len(delivery.unread_members(self))
		if count:
			self.db_set("reminded_on", today(), update_modified=False)
			delivery.start(self, "Reminder")
		return count

	# Approval ------------------------------------------------------------------

	def approvers(self):
		"""The approvers of the category and their delegates; the managers when there is no one else."""
		users = approvers_of(self.get_category(), self.sender)
		if not users:
			managers = frappe.get_all("Has Role", filters={"role": "Bulletin Manager", "parenttype": "User"}, pluck="parent")
			users = set(frappe.get_all("User", filters={"enabled": 1, "name": ("in", managers or [""])}, pluck="name")) - {self.sender, "Administrator"}
		return users

	def can_approve(self, user=None):
		user = user or frappe.session.user
		if self.status != "Pending Approval" or user == self.sender:
			return False
		return is_manager(user) or user in approvers_of(self.get_category(), self.sender)

	def ask_approvers(self):
		close_all_assignments(self.doctype, self.name, ignore_permissions=True)
		users = sorted(self.approvers())
		if users:
			assign_to._add(
				{"doctype": self.doctype, "name": self.name, "assign_to": users, "description": _("Approve the post: {0}").format(self.title)},
				ignore_permissions=True,
			)
			notify.send_raven(users, "Approve the post: {0}", self)

	def check_approver(self, seen=None):
		if not self.can_approve():
			frappe.throw(_("This post is not waiting for your approval"), frappe.PermissionError)
		if seen and get_datetime(seen) != get_datetime(self.modified):
			frappe.throw(_("The post was changed after you opened it. Read it again"), frappe.TimestampMismatchError)

	def approve(self, seen=None):
		self.check_approver(seen)
		if self.expires_on and getdate(self.expires_on) < getdate():
			frappe.throw(_("Its last day, {0}, has passed. Send it back so that the sender can set a new one").format(frappe.format_value(self.expires_on, "Date")))
		self.release(approved_by=frappe.session.user, approved_on=now_datetime())
		close_all_assignments(self.doctype, self.name, ignore_permissions=True)
		notify.notify_user(self, self.sender, "Your post was approved: {0}")

	def send_back(self, reason):
		self.check_approver()
		if not (reason or "").strip():
			frappe.throw(_("Write the reason to send back or reject"))
		self.change(status="Draft", return_reason=reason.strip())
		close_all_assignments(self.doctype, self.name, ignore_permissions=True)
		notify.notify_user(self, self.sender, "Your post was sent back: {0}")


def label_of(audience_type, name):
	field = {"User": "full_name", "Department": "department_name"}.get(audience_type)
	return (frappe.db.get_value(audience_type, name, field) if field else None) or (_(name) if audience_type == "Role" else name)


def resync_pending_posts(user):
	"""After a delegation of `user` changes: ask the right people about the posts waiting for approval."""
	for name in frappe.get_all("Bulletin Post", filters={"status": "Pending Approval"}, pluck="name"):
		doc = frappe.get_doc("Bulletin Post", name)
		asked = set(
			frappe.get_all("ToDo", filters={"reference_type": doc.doctype, "reference_name": name, "status": "Open"}, pluck="allocated_to")
		)
		if asked != doc.approvers():
			doc.ask_approvers()


# Called from the form and the board ---------------------------------------------


def _locked(name):
	doc = frappe.get_doc("Bulletin Post", name, for_update=True)
	doc.check_permission("read")
	return doc


@frappe.whitelist(methods=["POST"])
def publish(name: str, expires_on: str | None = None):
	doc = _locked(name)
	if doc.status == "Closed":
		doc.expires_on = expires_on or None
	doc.publish()
	return doc.status


@frappe.whitelist(methods=["POST"])
def withdraw(name: str):
	_locked(name).withdraw()


@frappe.whitelist(methods=["POST"])
def close(name: str):
	_locked(name).close()


@frappe.whitelist(methods=["POST"])
def mark_unread(name: str, tell: int = 0):
	_locked(name).mark_unread(bool(cint(tell)))


@frappe.whitelist(methods=["POST"])
def remind(name: str):
	return _locked(name).remind()


@frappe.whitelist(methods=["POST"])
def approve(name: str, seen: str | None = None):
	doc = _locked(name)
	doc.approve(seen)
	return doc.status


@frappe.whitelist(methods=["POST"])
def send_back(name: str, reason: str):
	_locked(name).send_back(reason)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def department_query(doctype, txt, searchfield, start, page_len, filters):
	"""The user's own department and those of their concurrent posts."""
	employee = frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"})
	return [(d, frappe.db.get_value("Department", d, "department_name")) for d in department_choices(employee) if txt.lower() in d.lower()]
