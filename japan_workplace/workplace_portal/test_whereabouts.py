# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Whereabouts (所在・行動予定) and phone messages (電話メモ), #13."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_to_date, get_datetime, now_datetime

from japan_workplace.ringi.doctype.ringi.test_ringi import as_user
from japan_workplace.schedule.test_schedule import MATE, ME, THIRD
from japan_workplace.schedule.test_schedule_api import clean
from japan_workplace.workplace_portal import directory, home, whereabouts
from japan_workplace.workplace_portal.doctype.phone_message.phone_message import mark
from japan_workplace.workplace_portal.test_portal import Portal, employee


class TestWhereabouts(Portal):
	def setUp(self):
		super().setUp()
		frappe.db.delete("Whereabouts", {"user": ("like", "sc-%")})
		frappe.local.lang = "en"

	def tearDown(self):
		super().tearDown()
		frappe.db.delete("Whereabouts", {"user": ("like", "sc-%")})

	def test_set_and_shown_where_the_schedule_shows_whereabouts(self):
		back = add_to_date(now_datetime(), hours=2)
		mine = as_user(MATE, whereabouts.set_mine, "Out", "ACME Corp.", str(back))
		self.assertTrue(mine["label"].startswith("Out: ACME Corp. (back "))
		self.assertEqual(as_user(MATE, whereabouts.get_mine)["destination"], "ACME Corp.")
		# the directory: the list and the person
		people = {p["id"]: p for p in as_user(ME, directory.get_people)["people"]}
		self.assertEqual(people[employee(MATE)]["now"], mine["label"])
		self.assertIsNone(people[employee(ME)]["now"])
		self.assertEqual(as_user(ME, directory.get_person, employee(MATE))["now"], mine["label"])
		# the home page of a colleague of the same department (MATE is in the division above ME's section)
		frappe.db.set_value("Employee", employee(ME), "department", self.division)
		self.addCleanup(frappe.db.set_value, "Employee", employee(ME), "department", self.section)
		rows = as_user(ME, home.get_part, "Department Today")["rows"]
		self.assertIn(mine["label"], [r["label"] for r in rows])
		# back at the desk
		as_user(MATE, whereabouts.clear_mine)
		self.assertIsNone(as_user(MATE, whereabouts.get_mine))
		self.assertIsNone(as_user(ME, directory.get_person, employee(MATE))["now"])

	def test_one_set_and_forgotten_goes_away(self):
		as_user(MATE, whereabouts.set_mine, "In a Meeting")
		frappe.db.set_value("Whereabouts", MATE, "set_on", add_days(now_datetime(), -1))
		self.assertIsNone(as_user(MATE, whereabouts.get_mine))
		self.assertIsNone(as_user(ME, directory.get_person, employee(MATE))["now"])

	def test_a_business_trip_shows_until_the_day_back(self):
		back = get_datetime(add_days(now_datetime(), 2)).replace(hour=18, minute=0, second=0, microsecond=0)
		as_user(MATE, whereabouts.set_mine, "Business Trip", "Osaka", str(back))
		label = as_user(MATE, whereabouts.get_mine)["label"]
		self.assertIn(f"{back.month}/{back.day} 18:00", label)
		entries = whereabouts.entries([MATE], add_days(now_datetime(), 2), add_days(now_datetime(), 3))
		self.assertEqual(len(entries), 1)
		self.assertFalse(
			whereabouts.entries([MATE], add_days(now_datetime(), 3), add_days(now_datetime(), 4))
		)

	def test_checks(self):
		with self.assertRaises(frappe.ValidationError):
			as_user(MATE, whereabouts.set_mine, "Sleeping")
		with self.assertRaises(frappe.ValidationError):
			as_user(MATE, whereabouts.set_mine, "Out", None, str(add_to_date(now_datetime(), hours=-1)))
		# Only one's own: there is no argument for someone else, and the DocType itself is closed.
		self.assertFalse(frappe.has_permission("Whereabouts", "read", user=ME))


class TestPhoneMessage(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from japan_workplace.schedule.test_schedule_api import make_people

		make_people(cls)
		frappe.db.commit()  # the people outlive a rollback, as in the other test modules

	def setUp(self):
		clean()
		frappe.db.delete("Phone Message", {"for_user": ("like", "sc-%")})
		frappe.local.lang = "en"

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def take(self, by=ME, to=MATE, **kw):
		def make():
			return frappe.get_doc(
				{
					"doctype": "Phone Message",
					"for_user": to,
					"caller": "Yamada",
					"caller_company": "ACME",
					"phone": "03-0000-0000",
					**kw,
				}
			).insert()

		return as_user(by, make)

	def test_taken_notified_and_listed(self):
		m = self.take(message="About the estimate")
		self.assertEqual((m.taken_by, m.status, m.title), (ME, "Unread", "Yamada (ACME)"))
		log = frappe.get_all(
			"Notification Log", filters={"for_user": MATE, "document_name": m.name}, pluck="subject"
		)
		self.assertEqual(len(log), 1)
		self.assertIn("Yamada (ACME)", log[0])
		part = as_user(MATE, home.get_part, "Phone Messages")
		self.assertEqual([(r["name"], r["unread"]) for r in part["rows"]], [(m.name, True)])
		self.assertEqual(part["unread"], 1)
		as_user(MATE, mark, m.name, "Opened")
		self.assertFalse(as_user(MATE, home.get_part, "Phone Messages")["rows"][0]["unread"])
		as_user(MATE, mark, m.name, "Done")
		self.assertEqual(as_user(MATE, home.get_part, "Phone Messages")["rows"], [])

	def test_only_the_two_of_them_read_it(self):
		m = self.take()
		self.assertTrue(frappe.has_permission("Phone Message", "read", doc=m.name, user=MATE))
		self.assertTrue(frappe.has_permission("Phone Message", "read", doc=m.name, user=ME))
		self.assertFalse(frappe.has_permission("Phone Message", "read", doc=m.name, user=THIRD))
		listed = as_user(THIRD, frappe.get_list, "Phone Message", pluck="name")
		self.assertNotIn(m.name, listed)
		self.assertIn(m.name, as_user(MATE, frappe.get_list, "Phone Message", pluck="name"))
		with self.assertRaises(frappe.PermissionError):
			as_user(THIRD, mark, m.name, "Done")
		with self.assertRaises(frappe.PermissionError):
			as_user(ME, mark, m.name, "Done")  # the one who took it does not decide it is done

	def test_corrected_by_the_taker_until_read(self):
		m = self.take()

		def correct(user, **values):
			def run():
				doc = frappe.get_doc("Phone Message", m.name)
				doc.update(values)
				doc.save()

			return as_user(user, run)

		correct(ME, phone="03-1111-1111")
		with self.assertRaises(frappe.PermissionError):
			correct(MATE, caller="Someone else")  # the recipient does not rewrite what was said
		as_user(MATE, mark, m.name, "Opened")
		with self.assertRaises(frappe.PermissionError):
			correct(ME, phone="03-2222-2222")

	def test_no_notification_to_oneself_and_a_disabled_user(self):
		m = self.take(by=MATE, to=MATE)
		self.assertFalse(frappe.get_all("Notification Log", filters={"document_name": m.name}))
		frappe.db.set_value("User", THIRD, "enabled", 0)
		with self.assertRaises(frappe.ValidationError):
			self.take(to=THIRD)
