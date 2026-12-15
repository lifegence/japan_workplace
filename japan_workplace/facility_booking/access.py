# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Who can see and book a facility (施設の公開範囲).

A facility with "Limit Who Can Book" is for the people in its departments (and their sub-departments). A person's
departments are their own and those of their concurrent posts active today (japan_hr_compliance). With no
department listed, the facility is for the employees of its company. Facility managers and the facility's
approvers always see it. Other facilities are for everyone, as before.

The rule is applied through permissions, so the Facility list and links, the availability page, the calendar and
the AI agent (which reads through get_list) all follow it. Bookings of a facility you cannot use are hidden too,
except your own.
"""

import frappe
from frappe import _

from japan_workplace.org import user_departments_and_company, within
from japan_workplace.rights import stored

MANAGER_ROLES = {"System Manager", "Facility Manager"}


def is_manager(user):
	return bool(set(frappe.get_roles(user)) & MANAGER_ROLES)


def restricted_facilities_for(user):
	"""Names of the restricted facilities the user may use (cached for the request)."""
	cache = getattr(frappe.local, "jw_facility_access", None)
	if cache is None:
		cache = frappe.local.jw_facility_access = {}
	if user in cache:
		return cache[user]
	from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import get_approvers

	departments, company = user_departments_and_company(user)
	allowed = set()
	for f in frappe.get_all("Facility", filters={"restrict_access": 1}, fields=["name", "company"]):
		listed = frappe.get_all(
			"Facility Department", filters={"parent": f.name, "parenttype": "Facility"}, pluck="department"
		)
		if listed:
			ok = within(departments, listed)
		else:
			ok = bool(company and f.company and company == f.company)
		if ok or user in get_approvers(frappe.get_cached_doc("Facility", f.name)):
			allowed.add(f.name)
	cache[user] = allowed
	return allowed


def can_use(facility, user=None):
	user = user or frappe.session.user
	if user == "Administrator" or is_manager(user):
		return True
	restricted = frappe.db.get_value("Facility", facility, "restrict_access")
	return not restricted or facility in restricted_facilities_for(user)


def clear_cache(*_args, **_kw):
	frappe.local.jw_facility_access = None


# Permission hooks -----------------------------------------------------------


def facility_has_permission(doc, ptype=None, user=None, debug=False):
	user = user or frappe.session.user
	if ptype not in ("read", "print", "report", None) or doc.is_new():
		return True  # writing is decided by the roles (managers only)
	if not doc.get("restrict_access"):
		return True
	return can_use(doc.name, user)


def facility_query_conditions(user=None):
	user = user or frappe.session.user
	if user == "Administrator" or is_manager(user):
		return ""
	names = restricted_facilities_for(user)
	allowed = ", ".join(frappe.db.escape(n) for n in names) or "''"
	return f"(ifnull(`tabFacility`.restrict_access, 0) = 0 or `tabFacility`.name in ({allowed}))"


# Only the person who made the booking (and managers) may do anything beyond these.
BOOKING_READ = ("read", "select", "report", "print", "export", None)


def booking_has_permission(doc, ptype=None, user=None, debug=False):
	"""Desk Users hold write, submit, cancel and delete on the DocType, not as "if owner" rows: the AI agent checks
	the DocType right before it opens the document, and an if-owner right reads as "no" there. The owner rule is
	therefore applied here, for every document and every way in."""
	user = user or frappe.session.user
	if ptype not in BOOKING_READ and not doc.is_new() and user != stored(doc, "owner").owner:
		return user == "Administrator" or is_manager(user)
	if doc.is_new() or not doc.get("facility") or user in (doc.get("booked_by"), doc.get("owner")):
		return True
	return can_use(doc.facility, user)


def booking_query_conditions(user=None):
	user = user or frappe.session.user
	if user == "Administrator" or is_manager(user):
		return ""
	names = restricted_facilities_for(user)
	allowed = ", ".join(frappe.db.escape(n) for n in names) or "''"
	u = frappe.db.escape(user)
	return (
		f"(`tabFacility Booking`.booked_by = {u} or `tabFacility Booking`.owner = {u} "
		f"or `tabFacility Booking`.facility in ({allowed}) "
		"or `tabFacility Booking`.facility in (select name from `tabFacility` where ifnull(restrict_access, 0) = 0))"
	)


def check_can_book(booking):
	"""Called from Facility Booking.validate: the booker must be able to use the facility."""
	if booking.flags.from_ringi or not booking.facility:
		return
	if not can_use(booking.facility, booking.booked_by or frappe.session.user):
		frappe.throw(
			_("Facility {0} is limited to some departments; you cannot book it").format(
				frappe.bold(booking.facility)
			),
			frappe.PermissionError,
		)
