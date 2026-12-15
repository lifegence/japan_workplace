# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from japan_workplace import person_name, setup
from japan_workplace.ringi.doctype.ringi.test_ringi import make_employee

USER = "name-order@example.com"


def names(user=USER):
	u = frappe.db.get_value("User", user, ["first_name", "last_name", "full_name"], as_dict=True)
	return u.first_name, u.last_name, u.full_name


class TestPersonName(IntegrationTestCase):
	def setUp(self):
		self.switch(1)
		frappe.delete_doc_if_exists("User", USER, force=True)
		frappe.get_doc({"doctype": "User", "email": USER, "first_name": "健", "last_name": "佐藤", "send_welcome_email": 0}).insert()
		self.addCleanup(self.switch, 1)

	def switch(self, on):
		doc = frappe.get_doc("Japan Workplace Settings")
		doc.family_name_first = on
		doc.save()

	def employee(self, **kw):
		name = make_employee(USER)
		frappe.db.set_value("Employee", name, {"first_name": "健", "last_name": "佐藤", "employee_name": "佐藤 健", **kw})
		doc = frappe.get_doc("Employee", name)
		doc.flags.ignore_mandatory = True  # other apps add mandatory fields
		return doc

	def test_which_names_are_turned_around(self):
		for parts, name in {
			("健", None, "佐藤"): "佐藤 健",
			("サクラ", None, "佐々木"): "佐々木 サクラ",
			("はな", None, "さとう"): "さとう はな",
			("John", None, "Smith"): "John Smith",
			("ジョン", None, "スミス"): "ジョン スミス",
			("佐藤 健", None, None): "佐藤 健",
		}.items():
			self.assertEqual(person_name.written(*parts), name)
		self.switch(0)
		self.assertEqual(person_name.written("健", None, "佐藤"), "健 佐藤")

	def test_user(self):
		self.assertEqual(names(), ("健", "佐藤", "佐藤 健"))
		self.assertEqual(person_name.full_name(USER), "佐藤 健")
		self.assertEqual(person_name.full_name("no-such@example.com"), "no-such@example.com")

	def test_names_made_by_frappe_itself(self):
		before = getattr(frappe.local, "fullnames", {})
		self.addCleanup(setattr, frappe.local, "fullnames", before)
		person_name.use_stored_names()
		self.assertEqual(frappe.utils.get_fullname(USER), "佐藤 健")

	def test_employee_and_the_user_filled_from_it(self):
		doc = self.employee(employee_name="健 佐藤")
		doc.save()
		self.assertEqual(doc.employee_name, "佐藤 健")
		# A user without a last name: ERPNext fills it by splitting 佐藤 健, the wrong way round.
		frappe.db.set_value("User", USER, {"first_name": "x", "last_name": None})
		doc.save()
		self.assertEqual(names(), ("健", "佐藤", "佐藤 健"))

	def test_whole_name_as_first_name(self):
		doc = self.employee(first_name="佐藤 健", last_name=None)
		frappe.db.set_value("User", USER, {"first_name": "佐藤 健", "last_name": None})
		for _i in range(2):
			doc.save()
			self.assertEqual(names(), ("佐藤 健", None, "佐藤 健"))

	def test_switching_changes_the_stored_names(self):
		employee = self.employee().name
		self.switch(0)
		self.assertEqual(names()[2], "健 佐藤")
		self.assertEqual(frappe.db.get_value("Employee", employee, "employee_name"), "健 佐藤")
		self.switch(1)
		self.assertEqual(names(), ("健", "佐藤", "佐藤 健"))
		self.assertEqual(frappe.db.get_value("Employee", employee, "employee_name"), "佐藤 健")

	def test_on_until_the_setting_is_saved(self):
		frappe.db.delete("Singles", {"doctype": person_name.SETTINGS, "field": person_name.FIELD})
		self.assertTrue(person_name.is_on())


class TestFirstCategories(IntegrationTestCase):
	def test_named_in_the_language_chosen_later(self):
		language = frappe.db.get_single_value("System Settings", "language")
		self.addCleanup(frappe.db.set_single_value, "System Settings", "language", language)
		frappe.db.delete("Bulletin Category", {"name": ("in", ("General Affairs", "総務"))})
		frappe.get_doc({"doctype": "Bulletin Category", "category_name": "General Affairs"}).insert()
		frappe.db.set_single_value("System Settings", "language", "en")
		setup.translate_first_categories()
		self.assertTrue(frappe.db.exists("Bulletin Category", "General Affairs"))
		frappe.db.set_single_value("System Settings", "language", "ja")
		setup.translate_first_categories()
		self.assertFalse(frappe.db.exists("Bulletin Category", "General Affairs"))
		self.assertEqual(frappe.db.get_value("Bulletin Category", "総務", "category_name"), "総務")
		self.assertIn("japan_workplace.setup.translate_first_categories", frappe.get_hooks("setup_wizard_success"))
