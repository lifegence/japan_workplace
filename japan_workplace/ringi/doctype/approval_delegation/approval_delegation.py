# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Approval Delegation (代理承認の設定): who may approve ringis (and facility bookings and bulletin posts) for a user during a period.

A delegation without a ringi type also covers facility bookings and posts on the bulletin board."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

MANAGER_ROLES = {"Ringi Manager", "System Manager"}


class ApprovalDelegation(Document):
	def validate(self):
		if not self.user:
			self.user = frappe.session.user
		manager = bool(set(frappe.get_roles()) & MANAGER_ROLES)
		if self.user != frappe.session.user and not manager:
			frappe.throw(_("You can set a delegate only for yourself"), frappe.PermissionError)
		if self.delegate == self.user:
			frappe.throw(_("The delegate must be someone else"))
		if getdate(self.to_date) < getdate(self.from_date):
			frappe.throw(_("To must be on or after From"))
		if not frappe.db.get_value("User", self.delegate, "enabled"):
			frappe.throw(_("{0} is disabled").format(self.delegate))

	def on_update(self):
		self.resync()

	def on_trash(self):
		self.flags.deleting = True
		self.resync()

	def resync(self):
		from japan_workplace.bulletin.doctype.bulletin_post.bulletin_post import resync_pending_posts
		from japan_workplace.facility_booking.doctype.facility_booking.facility_booking import resync_pending_bookings
		from japan_workplace.ringi.doctype.ringi.ringi import resync_open_ringis

		if self.flags.deleting:
			# The row still exists until the delete commits; hide it from delegates_of for this resync.
			frappe.db.set_value(self.doctype, self.name, "disabled", 1, update_modified=False)
		resync_open_ringis(self.user)
		resync_pending_bookings(self.user)
		resync_pending_posts(self.user)
