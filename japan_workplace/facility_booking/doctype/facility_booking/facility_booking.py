# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import json

import frappe
from frappe import _
from frappe.desk.form import assign_to
from frappe.desk.form.assign_to import close_all_assignments
from frappe.model.document import Document
from frappe.utils import add_days, add_months, cint, format_datetime, get_datetime, get_time, getdate, now_datetime, time_diff_in_hours

from japan_workplace import notify
from japan_workplace.facility_booking.access import booking_query_conditions, check_can_book
from japan_workplace.person_name import full_name
from japan_workplace.ringi.doctype.ringi.ringi import delegates_of

# Bookings in these states hold the time slot. Rejected and cancelled bookings free it.
HOLDING_STATES = ("Pending Approval", "Approved")
MANAGER_ROLES = {"Facility Manager", "System Manager"}


class FacilityBooking(Document):
	def onload(self):
		by_ringi = bool(self.facility and self.get_facility().approval_by_ringi)
		self.set_onload("can_approve", self.docstatus == 1 and self.status == "Pending Approval" and not by_ringi and can_approve(self))
		self.set_onload("approval_by_ringi", by_ringi)
		self.set_onload("ringi_type", by_ringi and self.get_facility().ringi_type)

	def validate(self):
		if not self.booked_by:
			self.booked_by = frappe.session.user
		if self.docstatus == 0:
			self.status = "Draft"
		self.validate_period()
		check_can_book(self)
		self.validate_facility()
		self.validate_attendees()
		self.check_overlap()

	def validate_period(self):
		start, end = get_datetime(self.from_datetime), get_datetime(self.to_datetime)
		if end <= start:
			frappe.throw(_("To must be later than From"))

	def validate_facility(self):
		facility = self.get_facility()
		capacity = max(cint(facility.quantity), 1)
		self.quantity = max(cint(self.quantity), 1)
		if self.quantity > capacity:
			frappe.throw(_("{0} has only {1}").format(frappe.bold(self.facility), capacity))
		if facility.disabled:
			frappe.throw(_("Facility {0} is disabled").format(frappe.bold(self.facility)))
		start, end = get_datetime(self.from_datetime), get_datetime(self.to_datetime)
		if facility.max_booking_hours and time_diff_in_hours(end, start) > facility.max_booking_hours:
			frappe.throw(
				_("Facility {0} can be booked for at most {1} hours").format(
					frappe.bold(self.facility), facility.max_booking_hours
				)
			)
		if facility.available_from or facility.available_to:
			if start.date() != end.date():
				frappe.throw(_("Facility {0} must be booked within a single day").format(frappe.bold(self.facility)))
			if facility.available_from and start.time() < get_time(facility.available_from):
				frappe.throw(_("Facility {0} is available from {1}").format(frappe.bold(self.facility), facility.available_from))
			if facility.available_to and end.time() > get_time(facility.available_to):
				frappe.throw(_("Facility {0} is available until {1}").format(frappe.bold(self.facility), facility.available_to))

	def validate_attendees(self):
		seen = set()
		for row in self.attendees:
			if row.user in seen:
				frappe.throw(_("Row {0}: {1} is listed more than once").format(row.idx, row.user))
			seen.add(row.user)

	def check_overlap(self, lock=False):
		"""Refuse the booking when the facility is fully booked at some moment of the requested period.

		A room has quantity 1, so any overlap refuses. An item with quantity N (for example 3 projectors) takes
		bookings while the peak of booked quantities in the period, plus this booking's, stays within N.
		"""
		if lock:
			# Serialise concurrent submissions for the same facility.
			frappe.db.get_value("Facility", self.facility, "name", for_update=True)
		clashes = frappe.get_all(
			"Facility Booking",
			filters={
				"facility": self.facility,
				"name": ("!=", self.name or ""),
				"docstatus": 1,
				"status": ("in", HOLDING_STATES),
				"from_datetime": ("<", self.to_datetime),
				"to_datetime": (">", self.from_datetime),
			},
			fields=["name", "title", "from_datetime", "to_datetime", "status", "quantity"],
			order_by="from_datetime asc",
		)
		if not clashes:
			return
		capacity = max(cint(self.get_facility().quantity), 1)
		wanted = max(cint(self.quantity), 1)
		peak = peak_quantity(clashes, self.from_datetime, self.to_datetime)
		if peak + wanted <= capacity:
			return
		c = clashes[0]
		frappe.throw(
			_("{0} is already booked from {1} to {2} ({3}, {4})").format(
				frappe.bold(self.facility),
				format_datetime(c.from_datetime),
				format_datetime(c.to_datetime),
				c.name,
				_(c.status, context="Facility Booking"),
			)
			+ ("<br>" + _("{0} of {1} are booked at the busiest time.").format(peak, capacity) if capacity > 1 else ""),
			title=_("Time slot not available"),
		)

	def before_submit(self):
		self.check_overlap(lock=True)
		facility = self.get_facility()
		self.status = "Pending Approval" if (facility.requires_approval or facility.approval_by_ringi) else "Approved"

	def on_submit(self):
		if self.notify_attendees:
			for r in self.attendees:
				notify.notify_user(self, r.user, "You were added to a schedule: {0}")
		if self.status == "Approved":
			self.create_event()
		elif self.get_facility().approval_by_ringi:
			notify.notify_user(self, self.booked_by, "Create a ringi to get your facility booking approved: {0}", force=True)
		else:
			self.notify_approvers()

	def on_cancel(self):
		self.db_set("status", "Cancelled")
		close_all_assignments(self.doctype, self.name, ignore_permissions=True)
		self.delete_event()

	def on_trash(self):
		self.delete_event(clear_link=False)

	def get_facility(self):
		return frappe.get_cached_doc("Facility", self.facility)

	# Approval ---------------------------------------------------------------

	def approve(self):
		self.ensure_pending()
		if self.get_facility().approval_by_ringi and not self.flags.from_ringi:
			frappe.throw(_("This facility is approved by a ringi. Create a ringi about this booking."))
		if not self.flags.from_ringi and not can_approve(self):
			frappe.throw(_("You are not allowed to approve this booking"), frappe.PermissionError)
		# Re-check: another booking may have been approved meanwhile only if overlaps were allowed.
		self.check_overlap(lock=True)
		on_behalf = acting_on_behalf_of(self)
		self.db_set(
			{"status": "Approved", "approved_by": frappe.session.user, "approved_on": now_datetime(), "on_behalf": 1 if on_behalf else 0}
		)
		close_all_assignments(self.doctype, self.name, ignore_permissions=True)
		self.create_event()
		self.add_comment("Info", _("Approved", context="Facility Booking") + (_(" on behalf of {0}").format(on_behalf) if on_behalf else ""))
		notify.notify_user(self, self.booked_by, "Your facility booking was approved: {0}")

	def reject(self, reason=None):
		self.ensure_pending()
		if not self.flags.from_ringi and not can_approve(self):
			frappe.throw(_("You are not allowed to reject this booking"), frappe.PermissionError)
		self.db_set(
			{
				"status": "Rejected",
				"approved_by": frappe.session.user,
				"approved_on": now_datetime(),
				"rejection_reason": reason,
			}
		)
		on_behalf = acting_on_behalf_of(self)
		if on_behalf:
			self.db_set("on_behalf", 1)
		close_all_assignments(self.doctype, self.name, ignore_permissions=True)
		self.add_comment("Info", _("Rejected: {0}").format(reason or "-") + (_(" on behalf of {0}").format(on_behalf) if on_behalf else ""))
		notify.notify_user(self, self.booked_by, "Your facility booking was rejected: {0}")

	def ensure_pending(self):
		if self.docstatus != 1 or self.status != "Pending Approval":
			frappe.throw(_("Only bookings that are Pending Approval can be approved or rejected"))

	def notify_approvers(self):
		users = approvers_with_delegates(self)
		if users:
			# The public `add` checks the session user's permission; the booker cannot assign the approver.
			assign_to._add(
				{
					"doctype": self.doctype,
					"name": self.name,
					"assign_to": sorted(users),
					"description": _("Approve the booking of {0}: {1}").format(self.facility, self.title),
				},
				ignore_permissions=True,
			)
			notify.send_raven(users, "Approve the facility booking: {0}", self)

	# Calendar ---------------------------------------------------------------

	def create_event(self):
		if self.event and frappe.db.exists("Event", self.event):
			return
		facility = self.get_facility()
		users = [self.booked_by] + [r.user for r in self.attendees if r.user != self.booked_by]
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": f"{self.title} ({self.facility})",
				"event_category": "Meeting",
				"event_type": "Private",
				"starts_on": self.from_datetime,
				"ends_on": self.to_datetime,
				"location": facility.location or self.facility,
				"description": self.notes,
				"reference_doctype": self.doctype,
				"reference_docname": self.name,
				"jw_visibility": self.visibility,
				"jw_show_as_free": self.show_as_free,
				"event_participants": [
					{"reference_doctype": "User", "reference_docname": u, "email": u} for u in users
				],
			}
		)
		event.flags.ignore_permissions = True
		event.insert()
		# The booker owns the event, so it appears in their own calendar and they can edit reminders.
		event.db_set("owner", self.booked_by, update_modified=False)
		# The Desk calendar lists owned, public and shared events (not participants), so share it with attendees.
		for user in users[1:]:
			frappe.share.add_docshare("Event", event.name, user, read=1, notify=0, flags={"ignore_share_permission": True})
		self.db_set("event", event.name)
		push_to_google_calendar(event.name, self.booked_by)

	def delete_event(self, clear_link=True):
		if not self.event:
			return
		if frappe.db.exists("Event", self.event):
			frappe.db.savepoint("jw_delete_event")
			try:
				frappe.delete_doc("Event", self.event, ignore_permissions=True, force=True)
			except Exception:
				if not frappe.db.get_value("Event", self.event, "google_calendar"):
					raise
				# Google refused to cancel its copy: delete the event here anyway and keep the error.
				frappe.db.rollback(save_point="jw_delete_event")
				frappe.log_error(
					title=f"Google Calendar: could not cancel event {self.event}",
					reference_doctype="Event",
					reference_name=self.event,
				)
				frappe.db.set_value("Event", self.event, {"google_calendar": None, "sync_with_google_calendar": 0})
				frappe.delete_doc("Event", self.event, ignore_permissions=True, force=True)
		if clear_link:
			self.db_set("event", None)


def push_to_google_calendar(event_name, user):
	"""Add the booking's event to the booker's Google Calendar (Japan Workplace Settings), through Frappe's own sync.

	Frappe pushes an Event when it has "Sync with Google Calendar" and a Google Calendar of the user. The flag is set
	after the event exists, inside a savepoint: if Google refuses, the event stays local, the error is logged and
	the approval goes on.
	"""
	if not frappe.db.get_single_value("Japan Workplace Settings", "sync_bookings_to_google"):
		return
	if not frappe.db.get_single_value("Google Settings", "enable"):
		return
	calendar = frappe.db.get_value("Google Calendar", {"user": user, "enable": 1, "push_to_google_calendar": 1}, "name")
	if not calendar:
		return
	frappe.db.savepoint("jw_google_calendar")
	try:
		event = frappe.get_doc("Event", event_name)
		event.sync_with_google_calendar = 1
		event.google_calendar = calendar
		event.flags.ignore_permissions = True
		event.save()  # Frappe's Event hook inserts it in Google Calendar
	except Exception:
		frappe.db.rollback(save_point="jw_google_calendar")
		frappe.log_error(title=f"Google Calendar: could not add event {event_name}", reference_doctype="Event", reference_name=event_name)


def get_approvers(facility) -> set[str]:
	users = set()
	if facility.approver:
		users.add(facility.approver)
	if facility.approver_role:
		users.update(
			frappe.get_all(
				"Has Role",
				filters={"role": facility.approver_role, "parenttype": "User"},
				pluck="parent",
			)
		)
	if facility.get("managing_department"):
		from japan_workplace.org import head_of

		head = head_of(facility.managing_department)
		if head:
			users.add(head)
	enabled = set(frappe.get_all("User", filters={"enabled": 1, "name": ("in", list(users) or [""])}, pluck="name"))
	return enabled


def can_approve(booking, user=None) -> bool:
	user = user or frappe.session.user
	roles = set(frappe.get_roles(user))
	if roles & MANAGER_ROLES:
		return True
	if user == booking.booked_by:
		return False  # no self-approval
	facility = booking.get_facility()
	if user == facility.approver or bool(facility.approver_role and facility.approver_role in roles):
		return True
	if facility.get("managing_department") and user in get_approvers(facility):
		return True
	return bool(acting_on_behalf_of(booking, user))


def acting_on_behalf_of(booking, user=None):
	"""Name of the approver the user stands in for (Approval Delegation without a ringi type), or None."""
	user = user or frappe.session.user
	approvers = get_approvers(booking.get_facility())
	if user in approvers:
		return None
	for approver in sorted(approvers):
		if approver != booking.booked_by and user in delegates_of(approver, None, exclude=booking.booked_by):
			return full_name(approver)
	return None


def approvers_with_delegates(booking) -> set[str]:
	users = get_approvers(booking.get_facility())
	users.discard(booking.booked_by)
	for approver in list(users):
		users.update(delegates_of(approver, None, exclude=booking.booked_by))
	return users


def resync_pending_bookings(user):
	"""After a delegation of `user` changes: re-assign the bookings waiting for approval."""
	from frappe.desk.form.assign_to import close_all_assignments as close

	for name in frappe.get_all("Facility Booking", filters={"docstatus": 1, "status": "Pending Approval"}, pluck="name"):
		doc = frappe.get_doc("Facility Booking", name)
		if user not in get_approvers(doc.get_facility()):
			continue
		wanted = approvers_with_delegates(doc)
		current = set(
			frappe.get_all(
				"ToDo", filters={"reference_type": doc.doctype, "reference_name": doc.name, "status": "Open"}, pluck="allocated_to"
			)
		)
		if wanted != current:
			close(doc.doctype, doc.name, ignore_permissions=True)
			doc.notify_approvers()


@frappe.whitelist()
def approve_booking(name: str):
	frappe.get_doc("Facility Booking", name).approve()


@frappe.whitelist()
def reject_booking(name: str, reason: str | None = None):
	frappe.get_doc("Facility Booking", name).reject(reason)


@frappe.whitelist()
def get_events(start, end, filters=None):
	"""Bookings for the calendar view. Rejected and cancelled bookings are not shown."""
	from frappe.desk.calendar import get_event_conditions

	conditions = get_event_conditions("Facility Booking", filters)
	visible = booking_query_conditions()  # facilities limited to some departments
	if visible:
		conditions += f" and {visible}"
	return frappe.db.sql(
		f"""
		select name, facility, title, from_datetime, to_datetime, status, docstatus,
			concat(title, ' / ', facility) as display_title,
			if(status = 'Approved', '#2e7d32', if(status = 'Pending Approval', '#f9a825', '#9e9e9e')) as color
		from `tabFacility Booking`
		where to_datetime >= %(start)s and from_datetime <= %(end)s
			and docstatus < 2 and status in ('Draft', 'Pending Approval', 'Approved')
			{conditions}
		""",
		{"start": start, "end": end},
		as_dict=True,
	)


@frappe.whitelist()
def get_facility_availability(facility: str, start: str, end: str):
	"""Holding bookings of a facility in a period (for availability checks in custom UIs)."""
	return frappe.get_all(
		"Facility Booking",
		filters={
			"facility": facility,
			"docstatus": 1,
			"status": ("in", HOLDING_STATES),
			"from_datetime": ("<", end),
			"to_datetime": (">", start),
		},
		fields=["name", "title", "from_datetime", "to_datetime", "status", "booked_by"],
		order_by="from_datetime",
	)


def peak_quantity(bookings, start, end) -> int:
	"""The largest total quantity booked at any moment between start and end."""
	start, end = get_datetime(start), get_datetime(end)
	events = []
	for b in bookings:
		s, e = max(get_datetime(b.from_datetime), start), min(get_datetime(b.to_datetime), end)
		if s < e:
			q = max(cint(b.get("quantity")), 1)
			events += [(s, q), (e, -q)]
	peak = current = 0
	# Ends sort before starts at the same moment: 10:00-11:00 and 11:00-12:00 do not add up.
	for _t, q in sorted(events, key=lambda x: (x[0], x[1])):
		current += q
		peak = max(peak, current)
	return peak


def _check_booker(doc):
	if frappe.session.user != doc.booked_by and not set(frappe.get_roles()) & MANAGER_ROLES:
		frappe.throw(_("Only the person who booked can change this booking"), frappe.PermissionError)


@frappe.whitelist()
def reschedule(name: str, from_datetime: str, to_datetime: str, facility: str | None = None, quantity: int | None = None):
	"""予約の変更: cancel the booking and submit an amended copy with the new time (and facility).

	One transaction: if the new slot is taken, the request fails and the original booking stays as it was.
	A facility that needs approval asks for it again.
	"""
	old = frappe.get_doc("Facility Booking", name)
	_check_booker(old)
	if old.docstatus != 1 or old.status not in HOLDING_STATES:
		frappe.throw(_("Only a booking that is Pending Approval or Approved can be changed"))
	new = frappe.copy_doc(old)
	new.amended_from = old.name
	new.update({"from_datetime": from_datetime, "to_datetime": to_datetime, "facility": facility or old.facility,
		"status": "Draft", "event": None, "approved_by": None, "approved_on": None, "on_behalf": 0, "rejection_reason": None,
		"notify_attendees": 0})
	if quantity:
		new.quantity = cint(quantity)
	old.flags.ignore_permissions = True
	old.cancel()
	new.flags.ignore_permissions = True
	new.insert()
	new.submit()
	return new.name


@frappe.whitelist()
def create_repeats(name: str, frequency: str = "Weekly", until: str | None = None, count: int | None = None):
	"""繰り返し予約: copy a submitted booking every day / week / month until a date or for a number of times.

	Each copy is submitted on its own; a copy whose slot is taken is skipped and reported, the others stay.
	"""
	first = frappe.get_doc("Facility Booking", name)
	_check_booker(first)
	if first.docstatus != 1:
		frappe.throw(_("Submit the booking first"))
	if frequency not in ("Daily", "Weekly", "Monthly"):
		frappe.throw(_("Choose Daily, Weekly or Monthly"))
	count = cint(count)
	if not count and not until:
		frappe.throw(_("Set an end date or a number of times"))
	limit = min(count or 100, 100)
	until = getdate(until) if until else None
	origin = first.repeat_of or first.name
	start, end = get_datetime(first.from_datetime), get_datetime(first.to_datetime)
	created, skipped = [], []
	for i in range(1, limit + 1):
		shift = {"Daily": lambda d: add_days(d, i), "Weekly": lambda d: add_days(d, 7 * i), "Monthly": lambda d: add_months(d, i)}[frequency]
		s, e = get_datetime(shift(start)), get_datetime(shift(end))
		if until and s.date() > until:
			break
		copy = frappe.copy_doc(first)
		copy.update({"from_datetime": s, "to_datetime": e, "repeat_of": origin, "status": "Draft", "event": None,
			"approved_by": None, "approved_on": None, "on_behalf": 0, "notify_attendees": 0})
		frappe.db.savepoint("fb_repeat_copy")
		try:
			copy.insert()
			copy.submit()
			created.append(copy.name)
		except frappe.ValidationError as e:
			frappe.db.rollback(save_point="fb_repeat_copy")
			frappe.clear_messages()
			skipped.append({"from_datetime": str(s), "reason": frappe.utils.strip_html(str(e))[:200]})
	if first.repeat_of is None and created:
		first.db_set("repeat_of", origin, update_modified=False)
	return {"created": created, "skipped": skipped}


@frappe.whitelist()
def cancel_following(name: str):
	"""Cancel this booking and the later bookings of its repeating series (the earlier ones stay)."""
	doc = frappe.get_doc("Facility Booking", name)
	_check_booker(doc)
	origin = doc.repeat_of or doc.name
	names = frappe.get_all(
		"Facility Booking",
		filters={"repeat_of": origin, "docstatus": 1, "from_datetime": (">=", doc.from_datetime)},
		pluck="name",
	)
	if doc.name not in names and doc.docstatus == 1:
		names.append(doc.name)
	for n in names:
		b = frappe.get_doc("Facility Booking", n)
		b.flags.ignore_permissions = True
		b.cancel()
	return names
