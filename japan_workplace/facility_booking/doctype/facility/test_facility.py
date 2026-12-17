# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe.tests import IntegrationTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ["Company", "User", "Role", "Department", "Ringi Type"]


class TestFacility(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_approval_needs_an_approver(self):
		doc = frappe.get_doc({"doctype": "Facility", "facility_name": "GW Test No Approver", "requires_approval": 1})
		with self.assertRaises(frappe.ValidationError):
			doc.insert()
		doc.approver_role = "System Manager"
		doc.insert()

	def test_available_hours_order(self):
		doc = frappe.get_doc(
			{"doctype": "Facility", "facility_name": "GW Test Hours", "available_from": "18:00:00", "available_to": "09:00:00"}
		)
		with self.assertRaises(frappe.ValidationError):
			doc.insert()
