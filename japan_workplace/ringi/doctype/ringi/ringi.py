# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Ringi (稟議): an application approved along a route of people decided when it is applied.

- The route comes from a Ringi Route Template matched on type, company and amount. "Superior" is resolved from
  Employee.reports_to, "Department Head" from the head set on the Department (walking up the department tree),
  "Role" expands to every enabled user with the role. The applicant is never an approver.
- The ringi's department is the applicant's department, or a department of a concurrent post active today
  (JP Concurrent Post of japan_hr_compliance, when installed). For a concurrent post, "Superior" starts from the
  reports-to of that post.
- Steps with the same step number form a group processed in parallel (合議): "All" waits for every approver,
  "Any" completes on the first approval. Groups are processed in step-number order; the last group decides.
- Options of the ringi type: "Skip Repeated Approvers" (自動承認) approves a step automatically when its approver
  already approved this round; "Allow Approving Ahead" (引き上げ承認) lets an approver of a later step approve before
  their turn, skipping the steps before theirs. Both are written on the step (note) and in the timeline.
- Send back (差し戻し) returns the ringi to the applicant; re-applying starts a new round with the same route.
  Earlier rounds stay in the steps table as the record.
- Only the applicant edits, and only in Draft or Returned. Everything else changes through the actions below.
"""

import frappe
from frappe import _
from frappe.desk.form import assign_to
from frappe.model.document import Document
from frappe.utils import cint, flt, getdate, now_datetime, nowdate

from japan_workplace import notify
from japan_workplace.org import department_choices, head_of, superior_of
from japan_workplace.person_name import full_name
from japan_workplace.rights import stored
from japan_workplace.ringi import form as ringi_form

EDITABLE_STATES = ("Draft", "Returned")
OPEN_STATES = ("In Approval",)
MANAGER_ROLES = {"Ringi Manager", "System Manager"}
CONTENT_FIELDS = (
	"title",
	"ringi_type",
	"company",
	"amount",
	"currency",
	"description",
	"department",
	"reference_doctype",
	"reference_name",
)


class Ringi(Document):
	def onload(self):
		user = frappe.session.user
		rows = self.pending_rows_of(user)
		self.set_onload("my_pending", bool(rows))
		self.set_onload("on_behalf_of", rows[0].approver_name or rows[0].approver if rows and rows[0].approver != user else None)
		self.set_onload("my_circulation", bool(self.my_circulation_row(user)))
		self.set_onload("can_approve_ahead", not rows and bool(self.ahead_rows_of(user)))
		self.set_onload("is_applicant", user == self.applicant)

	def before_insert(self):
		self.applicant = frappe.session.user
		self.status = "Draft"
		self.current_round = 0

	def validate(self):
		if not self.is_new():
			self.applicant = stored(self, "applicant").applicant
		elif not self.applicant:
			self.applicant = frappe.session.user
		if self.status in EDITABLE_STATES:
			self.applicant_name = full_name(self.applicant)  # fetched before this runs, when there was no applicant yet
		self.set_employee()
		if self.company and not self.currency:
			self.currency = frappe.get_cached_value("Company", self.company, "default_currency")
		if self.status in EDITABLE_STATES and not self.flags.ringi_action:
			ringi_form.sync(self)
			ringi_form.check_values(self)
		if flt(self.amount) < 0:
			frappe.throw(_("Amount cannot be negative"))
		if not self.flags.ringi_action:
			self.check_edit_allowed()
			if not self.is_new() and self.has_value_changed("department") and self.draft_rows() and self.route_template:
				# The prepared route was resolved for the old department (superior of a concurrent post, department head).
				self.build_route()
				frappe.msgprint(_("The approval route was built again for the new department"), alert=True)

	def set_employee(self):
		emp = frappe.db.get_value("Employee", {"user_id": self.applicant, "status": "Active"}, ["name", "department"], as_dict=True)
		self.employee = emp.name if emp else None
		if self.status not in EDITABLE_STATES and not self.is_new():
			return  # the department of an applied ringi stays as applied, even after a transfer
		choices = department_choices(self.employee)
		if not self.department or self.department not in choices:
			if self.department and not self.flags.ringi_action and self.has_value_changed("department"):
				frappe.throw(_("Department {0} is neither your department nor one of your concurrent posts").format(self.department))
			self.department = choices[0] if choices else None

	def check_edit_allowed(self):
		if self.is_new():
			return
		before = self.get_doc_before_save()
		if not before:
			return
		manager = bool(set(frappe.get_roles()) & MANAGER_ROLES)
		if before.status not in EDITABLE_STATES:
			changed = [f for f in CONTENT_FIELDS if str(before.get(f) or "") != str(self.get(f) or "")]
			if changed or self.steps_signature(before) != self.steps_signature(self) or ringi_form.signature(before) != ringi_form.signature(self):
				frappe.throw(_("A ringi can be edited only while it is Draft or Returned"))
		elif frappe.session.user != self.applicant and not manager:
			frappe.throw(_("Only the applicant can edit this ringi"), frappe.PermissionError)
		if self.status != before.status:
			frappe.throw(_("The status changes only through the ringi actions"))
		# The record of earlier rounds is never edited.
		if self.steps_signature(before, done_only=True) != self.steps_signature(self, done_only=True):
			frappe.throw(_("The approval record cannot be edited"))

	@staticmethod
	def steps_signature(doc, done_only=False):
		rows = doc.get("steps") or []
		if done_only:
			rows = [r for r in rows if cint(r.round) and cint(r.round) <= cint(doc.current_round)]
		return [(r.round, r.step_no, r.step_type, r.approver, r.group_rule, r.status, r.acted_by, r.comment) for r in rows]

	def on_trash(self):
		if self.status != "Draft":
			frappe.throw(_("Only a Draft ringi can be deleted"))

	# Route ------------------------------------------------------------------

	def draft_rows(self):
		"""Rows of the route being prepared (round 0): built from the template, editable in Draft and Returned."""
		return [r for r in self.steps if not cint(r.round)]

	def build_route(self):
		self.ensure_status(EDITABLE_STATES)
		template = find_template(self.ringi_type, self.company, self.amount)
		if not template:
			frappe.throw(_("No approval route template matches this ringi (type, company and amount)"))
		self.route_template = template.name
		self.set("steps", [r for r in self.steps if cint(r.round)])
		for t in sorted(template.steps, key=lambda r: (r.step_no, r.idx)):
			users = resolve_approvers(t, self.applicant, department=self.department)
			if not users and resolve_approvers(t, self.applicant, keep_applicant=True, department=self.department) == [self.applicant]:
				continue  # the applicant holds this step themselves (e.g. a manager applying): skip it
			if not users:
				frappe.throw(
					_("Step {0}: no approver found ({1})").format(t.step_no, _(t.approver_source)),
					title=_("Approval route"),
				)
			for user in users:
				self.append(
					"steps",
					{"round": 0, "step_no": t.step_no, "step_type": t.step_type, "approver": user, "group_rule": t.group_rule, "status": "Waiting"},
				)

	def apply(self):
		"""申請: start a new round with the prepared route (built from the template if there is none)."""
		self.ensure_status(EDITABLE_STATES)
		if frappe.session.user != self.applicant:
			frappe.throw(_("Only the applicant can apply"), frappe.PermissionError)
		ringi_form.check_complete(self)
		route = self.draft_rows()
		if not route and self.current_round:
			# Re-applying after a send-back: the route of the last round again.
			last = [r for r in self.steps if cint(r.round) == cint(self.current_round)]
			route = [frappe._dict(step_no=r.step_no, step_type=r.step_type, approver=r.approver, group_rule=r.group_rule) for r in last]
		if not route:
			self.build_route()
			route = self.draft_rows()
		if not route:
			frappe.throw(_("The approval route is empty"))
		self.validate_route(route)
		new_round = cint(self.current_round) + 1
		keep = [r for r in self.steps if cint(r.round)]
		self.set("steps", keep)
		for r in sorted(route, key=lambda r: cint(r.step_no)):
			self.append(
				"steps",
				{
					"round": new_round,
					"step_no": r.step_no,
					"step_type": r.step_type,
					"approver": r.approver,
					"group_rule": r.group_rule or "All",
					"status": "Waiting",
				},
			)
		self.current_round = new_round
		self.status = "In Approval"
		self.applied_on = now_datetime()
		self.decided_on = None
		self.activate_next_group()
		self.save_action()
		self.add_comment("Info", _("Applied (round {0})").format(new_round))

	def validate_route(self, rows):
		if not [r for r in rows if r.step_type != "Circulation"]:
			frappe.throw(_("The approval route is empty"))
		for r in rows:
			if not r.approver:
				frappe.throw(_("Step {0}: approver is missing").format(r.step_no))
			if r.approver == self.applicant:
				frappe.throw(_("The applicant cannot be an approver (step {0})").format(r.step_no))
			if not frappe.db.get_value("User", r.approver, "enabled"):
				frappe.throw(_("Step {0}: {1} is disabled").format(r.step_no, r.approver))
		seen = set()
		for r in rows:
			key = (cint(r.step_no), r.approver)
			if key in seen:
				frappe.throw(_("Step {0}: {1} is listed more than once").format(r.step_no, r.approver))
			seen.add(key)

	# Progress ---------------------------------------------------------------

	def round_rows(self):
		return [r for r in self.steps if cint(r.round) == cint(self.current_round) and cint(self.current_round)]

	def approval_rows(self):
		"""Rows that take part in approval (circulation rows only receive the ringi after it is decided)."""
		return [r for r in self.round_rows() if r.step_type != "Circulation"]

	def circulation_rows(self):
		return [r for r in self.round_rows() if r.step_type == "Circulation"]

	def current_group(self):
		pending = [r for r in self.approval_rows() if r.status == "Pending"]
		if not pending:
			return []
		no = min(cint(r.step_no) for r in pending)
		return [r for r in self.approval_rows() if cint(r.step_no) == no]

	def pending_rows_of(self, user):
		"""The rows the user may act on now: their own first, then rows of people they stand in for (代理)."""
		if self.status not in OPEN_STATES:
			return []
		pending = [r for r in self.current_group() if r.status == "Pending"]
		own = [r for r in pending if r.approver == user]
		if own or user == self.applicant:
			return own
		return [r for r in pending if user in delegates_of(r.approver, self.ringi_type, exclude=self.applicant)]

	def activate_next_group(self):
		waiting = [r for r in self.approval_rows() if r.status == "Waiting"]
		if not waiting:
			self.status = "Decided"
			self.decided_on = now_datetime()
			for r in self.circulation_rows():
				if r.status == "Waiting":
					r.status = "Pending"
			return
		no = min(cint(r.step_no) for r in waiting)
		for r in waiting:
			if cint(r.step_no) == no:
				r.status = "Pending"
		self.auto_approve_repeated()

	def type_option(self, field):
		return cint(frappe.get_cached_value("Ringi Type", self.ringi_type, field)) if self.ringi_type else 0

	@staticmethod
	def group_done(group):
		approved = [r for r in group if r.status == "Approved"]
		return bool(approved) and (any(r.group_rule == "Any" for r in approved) or len(approved) == len(group))

	def finish_group(self, group):
		for r in group:
			if r.status in ("Pending", "Waiting"):
				r.status = "Skipped"
		self.activate_next_group()

	def auto_approve_repeated(self):
		"""自動承認: a pending step whose approver already approved in this round is approved without asking again."""
		if not self.type_option("auto_approve_repeat"):
			return
		group = self.current_group()
		done = {r.acted_by: r for r in self.approval_rows() if r.status == "Approved" and r.acted_by}
		hit = False
		for r in group:
			if r.status == "Pending" and r.approver in done:
				r.status = "Approved"
				r.acted_on = now_datetime()
				r.note = _("Approved automatically: already approved at step {0}").format(done[r.approver].step_no)
				hit = True
				self.add_comment("Info", _("Step {0}: approved automatically for {1}").format(r.step_no, r.approver_name or r.approver))
		if hit and self.group_done(group):
			self.finish_group(group)

	def ahead_rows_of(self, user):
		"""引き上げ承認: the user's own rows in a later group, when the type allows approving ahead."""
		if self.status not in OPEN_STATES or not self.type_option("allow_pull_up"):
			return []
		current = self.current_group()
		if not current:
			return []
		no = cint(current[0].step_no)
		return [r for r in self.approval_rows() if r.status == "Waiting" and r.approver == user and cint(r.step_no) > no]

	def approve_ahead(self, row, comment=None):
		user = frappe.session.user
		no = cint(row.step_no)
		skipped = sorted({cint(r.step_no) for r in self.approval_rows() if r.status in ("Pending", "Waiting") and cint(r.step_no) < no})
		for r in self.approval_rows():
			if r.status in ("Pending", "Waiting") and cint(r.step_no) < no:
				r.status = "Skipped"
				r.note = _("Skipped: {0} at step {1} approved ahead").format(full_name(user) or user, no)
		row.status = "Approved"
		row.acted_by = user
		row.acted_on = now_datetime()
		row.comment = comment
		row.note = _("Approved ahead of steps {0}").format(", ".join(map(str, skipped)))
		group = [r for r in self.approval_rows() if cint(r.step_no) == no]
		if self.group_done(group):
			self.finish_group(group)
		else:
			for r in group:
				if r.status == "Waiting":
					r.status = "Pending"
			self.auto_approve_repeated()
		self.save_action()
		self.add_comment(
			"Info",
			_("Approved ahead, skipping steps {0}").format(", ".join(map(str, skipped))) + (f": {comment}" if comment else ""),
		)

	def act(self, decision, comment=None):
		user = frappe.session.user
		rows = self.pending_rows_of(user)
		if not rows and decision == "Approved" and (ahead := self.ahead_rows_of(user)):
			return self.approve_ahead(ahead[0], comment)
		if not rows:
			frappe.throw(_("This ringi is not waiting for your approval"), frappe.PermissionError)
		row = rows[0]
		row.acted_by = user
		row.on_behalf = 1 if user != row.approver else 0
		row.acted_on = now_datetime()
		row.comment = comment
		group = self.current_group()
		if decision == "Approved":
			row.status = "Approved"
			if self.group_done(group):
				self.finish_group(group)
		else:
			row.status = decision  # Returned or Rejected
			self.skip_open_rows()
			self.status = "Returned" if decision == "Returned" else "Rejected"
			if decision == "Rejected":
				self.decided_on = now_datetime()
		self.save_action()
		labels = {"Approved": _("Approved", context="Ringi Step"), "Returned": _("Sent back"), "Rejected": _("Rejected")}
		who = _(" on behalf of {0}").format(row.approver_name or row.approver) if row.on_behalf else ""
		self.add_comment("Info", f"{labels[decision]} ({_(row.step_type)}){who}" + (f": {comment}" if comment else ""))

	def skip_open_rows(self):
		for r in self.round_rows():
			if r.status in ("Pending", "Waiting"):
				r.status = "Skipped"

	def withdraw(self):
		self.ensure_status(("In Approval", "Returned"))
		if frappe.session.user != self.applicant:
			frappe.throw(_("Only the applicant can withdraw"), frappe.PermissionError)
		self.skip_open_rows()
		self.status = "Withdrawn"
		self.save_action()
		self.add_comment("Info", _("Withdrawn"))

	# Circulation (回覧) -------------------------------------------------------

	def my_circulation_row(self, user):
		if self.status != "Decided":
			return None
		return next((r for r in self.circulation_rows() if r.approver == user and r.status == "Pending"), None)

	def confirm_read(self):
		row = self.my_circulation_row(frappe.session.user)
		if not row:
			frappe.throw(_("This ringi is not circulating to you"), frappe.PermissionError)
		row.status = "Read"
		row.acted_by = frappe.session.user
		row.acted_on = now_datetime()
		self.save_action()

	def add_circulation(self, users):
		self.ensure_status(("Decided",))
		if frappe.session.user != self.applicant and not set(frappe.get_roles()) & MANAGER_ROLES:
			frappe.throw(_("Only the applicant can add people to the circulation"), frappe.PermissionError)
		present = {r.approver for r in self.circulation_rows()}
		step_no = max([cint(r.step_no) for r in self.round_rows()] or [0]) + 1
		added = []
		for user in users:
			if user in present or user == self.applicant or not frappe.db.get_value("User", user, "enabled"):
				continue
			self.append(
				"steps",
				{"round": self.current_round, "step_no": step_no, "step_type": "Circulation", "approver": user, "status": "Pending"},
			)
			present.add(user)
			added.append(user)
		if added:
			self.save_action()
		return added

	# Common -----------------------------------------------------------------

	def ensure_status(self, states):
		if self.status not in states:
			frappe.throw(_("Not allowed while the ringi is {0}").format(_(self.status, context="Ringi")))

	def save_action(self):
		self.flags.ringi_action = True
		self.save(ignore_permissions=True)
		self.sync_todos()
		before = self.get_doc_before_save()
		if before and before.status != self.status:
			notify.notify_applicant(self)
			self.sync_reference()

	def sync_reference(self):
		"""A facility approved by ringi follows the ringi: decided → approved, rejected / withdrawn → rejected."""
		if self.reference_doctype != "Facility Booking" or not self.reference_name:
			return
		booking = frappe.get_doc("Facility Booking", self.reference_name)
		facility = booking.get_facility()
		if booking.docstatus != 1 or booking.status != "Pending Approval" or not facility.approval_by_ringi:
			return
		if facility.ringi_type and facility.ringi_type != self.ringi_type:
			return
		booking.flags.from_ringi = True
		if self.status == "Decided":
			booking.approve()
		elif self.status in ("Rejected", "Withdrawn"):
			booking.reject(_("Ringi {0}: {1}").format(self.name, _(self.status, context="Ringi")))

	def sync_todos(self):
		"""ToDo for each pending approver and their delegates, and for each unread circulation; close the rest.

		Delegates are also written on the row (",a,b,") so that they can read the ringi (has_permission).
		"""
		approve, circulate = set(), set()
		if self.status in OPEN_STATES:
			for r in self.current_group():
				if r.status != "Pending":
					continue
				approve.add(r.approver)
				delegates = delegates_of(r.approver, self.ringi_type, exclude=self.applicant)
				approve.update(delegates)
				value = ("," + ",".join(sorted(delegates)) + ",") if delegates else None
				if (r.delegates or None) != value:
					r.db_set("delegates", value, update_modified=False)
		elif self.status == "Decided":
			circulate = {r.approver for r in self.circulation_rows() if r.status == "Pending"}
		wanted = approve | circulate
		open_todos = frappe.get_all(
			"ToDo",
			filters={"reference_type": self.doctype, "reference_name": self.name, "status": "Open"},
			fields=["name", "allocated_to"],
		)
		for t in open_todos:
			if t.allocated_to not in wanted:
				frappe.db.set_value("ToDo", t.name, "status", "Closed")
		already = {t.allocated_to for t in open_todos}
		for users, text, kind in (
			(approve, _("Approve the ringi: {0}"), "approve"),
			(circulate, _("Read the decided ringi: {0}"), "circulate"),
		):
			new = sorted(users - already)
			if new:
				assign_to._add(
					{"doctype": self.doctype, "name": self.name, "assign_to": new, "description": text.format(self.title)},
					ignore_permissions=True,
				)
				notify.notify_assigned(self, new, kind)


def delegates_of(user, ringi_type=None, exclude=None, on=None):
	"""Users who stand in for `user` today (Approval Delegation), never the applicant of the ringi."""
	on = getdate(on or nowdate())
	rows = frappe.get_all(
		"Approval Delegation",
		filters={"user": user, "disabled": 0, "from_date": ("<=", on), "to_date": (">=", on)},
		fields=["delegate", "ringi_type"],
	)
	return {
		r.delegate
		for r in rows
		if (not r.ringi_type or r.ringi_type == ringi_type) and r.delegate not in (user, exclude)
		and frappe.db.get_value("User", r.delegate, "enabled")
	}


def resync_open_ringis(user):
	"""After a delegation changes: refresh ToDos of the ringis waiting for `user`."""
	names = frappe.get_all(
		"Ringi Step",
		filters={"parenttype": "Ringi", "approver": user, "status": "Pending"},
		pluck="parent",
		distinct=True,
	)
	for name in names:
		doc = frappe.get_doc("Ringi", name)
		if doc.status in OPEN_STATES:
			doc.sync_todos()


# Route resolution -----------------------------------------------------------


def find_template(ringi_type, company, amount):
	amount = flt(amount)
	candidates = []
	for t in frappe.get_all(
		"Ringi Route Template",
		filters={"disabled": 0},
		fields=["name", "ringi_type", "company", "min_amount", "max_amount", "priority"],
	):
		if t.ringi_type and t.ringi_type != ringi_type:
			continue
		if t.company and t.company != company:
			continue
		if amount < flt(t.min_amount) or (flt(t.max_amount) and amount > flt(t.max_amount)):
			continue
		specificity = bool(t.ringi_type) + bool(t.company)
		candidates.append((cint(t.priority), specificity, flt(t.min_amount), t.name))
	if not candidates:
		return None
	return frappe.get_doc("Ringi Route Template", max(candidates)[3])


def resolve_approvers(template_step, applicant, keep_applicant=False, department=None):
	src = template_step.approver_source
	if src == "User":
		users = [template_step.user] if template_step.user else []
	elif src == "Superior":
		u = superior_of(applicant, template_step.level or 1, department)
		users = [u] if u else []
	elif src == "Department Head":
		u = head_of(department, template_step.level or 1)
		users = [u] if u else []
	elif src == "Role":
		users = sorted(
			set(frappe.get_all("Has Role", filters={"role": template_step.role, "parenttype": "User"}, pluck="parent"))
		)
	else:
		users = []
	enabled = set(frappe.get_all("User", filters={"enabled": 1, "name": ("in", users or [""])}, pluck="name"))
	return [
		u for u in users if u in enabled and (keep_applicant or u != applicant) and u not in ("Administrator", "Guest")
	]


# Permissions ----------------------------------------------------------------


def is_participant(doc, user):
	"""Applicant, approvers on the route, their current delegates, and circulation once it has started.

	Approvers and delegates come in only with a round that has been applied: the route being prepared (round 0) is
	part of the applicant's draft, which no one else reads before it is applied."""
	if user in (doc.get("applicant"), doc.get("owner")):
		return True
	for r in doc.get("steps") or []:
		if not cint(r.round):
			continue
		if r.approver == user and not (r.step_type == "Circulation" and r.status == "Waiting"):
			return True
		if r.delegates and f",{user}," in r.delegates:
			return True
	return False


def has_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	if set(frappe.get_roles(user)) & MANAGER_ROLES:
		return True
	if doc.is_new() if hasattr(doc, "is_new") else not doc.get("name"):
		return True
	if ptype in ("read", "print", "email", "share", None):
		return is_participant(doc, user)
	# Writing and deleting: the applicant only (the state checks are in validate and on_trash).
	return user in stored(doc, "applicant", "owner").values()


def get_permission_query_conditions(user=None):
	user = user or frappe.session.user
	if set(frappe.get_roles(user)) & MANAGER_ROLES:
		return ""
	u = frappe.db.escape(user)
	return (
		f"(`tabRingi`.applicant = {u} or `tabRingi`.owner = {u} or exists (select 1 from `tabRingi Step` s "
		f"where s.parent = `tabRingi`.name and s.parenttype = 'Ringi' and s.round > 0 and ("
		f"(s.approver = {u} and not (s.step_type = 'Circulation' and s.status = 'Waiting')) "
		f"or s.delegates like {frappe.db.escape('%,' + user + ',%')})))"
	)


# API ------------------------------------------------------------------------


def _get(name):
	doc = frappe.get_doc("Ringi", name)
	doc.check_permission("read")
	return doc


@frappe.whitelist()
def build_route(name: str):
	doc = _get(name)
	if frappe.session.user != doc.applicant:
		frappe.throw(_("Only the applicant can prepare the route"), frappe.PermissionError)
	doc.build_route()
	doc.save_action()
	return doc.as_dict()


@frappe.whitelist()
def apply(name: str):
	_get(name).apply()


@frappe.whitelist()
def approve(name: str, comment: str | None = None):
	_get(name).act("Approved", comment)


@frappe.whitelist()
def send_back(name: str, comment: str | None = None):
	if not (comment or "").strip():
		frappe.throw(_("Write the reason for sending back"))
	_get(name).act("Returned", comment)


@frappe.whitelist()
def reject(name: str, comment: str | None = None):
	if not (comment or "").strip():
		frappe.throw(_("Write the reason for rejecting"))
	_get(name).act("Rejected", comment)


@frappe.whitelist()
def withdraw(name: str):
	_get(name).withdraw()


@frappe.whitelist()
def confirm_read(name: str):
	_get(name).confirm_read()


@frappe.whitelist()
def add_circulation(name: str, users: str | list):
	if isinstance(users, str):
		users = frappe.parse_json(users) if users.strip().startswith("[") else [u.strip() for u in users.split(",") if u.strip()]
	return _get(name).add_circulation(users)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def department_query(doctype, txt, searchfield, start, page_len, filters):
	"""Department field of a ringi: the applicant's department and those of their active concurrent posts."""
	applicant = (filters or {}).get("applicant") or frappe.session.user
	employee = frappe.db.get_value("Employee", {"user_id": applicant, "status": "Active"}, "name")
	txt = (txt or "").lower()
	rows = [(d, frappe.db.get_value("Department", d, "department_name") or d) for d in department_choices(employee)]
	rows = [r for r in rows if txt in r[0].lower() or txt in r[1].lower()]
	return rows[cint(start) : cint(start) + cint(page_len)]
