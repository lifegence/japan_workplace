# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import json

import frappe
from frappe.utils import add_days, get_last_day_of_week, getdate, nowdate

from japan_workplace.ringi.doctype.ringi.test_ringi import as_user
from japan_workplace.schedule.test_schedule import ADMIN, MATE, ME, add_event
from japan_workplace.workplace_portal import home, personal
from japan_workplace.workplace_portal.test_portal import Portal, make_layout

SETTINGS = "Japan Workplace Settings"


def listed(doctype="ToDo", **kw):
	return {"part": "List", "column": "Center", "document_type": doctype, "list_filters": "[]", **kw}


class TestPersonalPage(Portal):
	def setUp(self):
		super().setUp()
		frappe.db.delete("ToDo", {"allocated_to": ("like", "sc-%")})
		for doctype in ("Workplace Personal Page", "Workplace Home Layout"):
			for name in frappe.get_all(doctype, pluck="name"):
				frappe.delete_doc(doctype, name, force=True)
		frappe.db.set_single_value(SETTINGS, "allow_personal_pages", 1)

	def save(self, *parts, user=ME, **kw):
		as_user(user, personal.save, list(parts), **kw)

	def layout(self, user=ME, of=None):
		return as_user(user, home.get_layout, of)

	def rows(self, user=ME):
		part = next(p for p in self.layout(user)["parts"] if p["part"] == "List")
		return as_user(user, home.get_part, "List", rows=part["rows"], row=part["row"])

	def todo(self, text, user=ME, **kw):
		return frappe.get_doc({"doctype": "ToDo", "allocated_to": user, "description": text, "status": "Open", **kw}).insert(ignore_permissions=True)

	def test_own_page_is_used_only_by_its_owner(self):
		make_layout("SC Everyone", priority=9)
		self.save({"part": "My ToDo", "column": "Right"}, {"part": "Announcements", "column": "Left"})
		mine = self.layout()
		self.assertEqual([(p["part"], p["column"]) for p in mine["parts"]], [("My ToDo", "Right"), ("Announcements", "Left")])
		self.assertEqual((mine["own"], mine["layout"]), (True, None))
		self.assertEqual((self.layout(MATE)["own"], self.layout(MATE)["layout"]), (False, "SC Everyone"))
		self.assertTrue(self.layout(ADMIN, of=ME)["own"])
		self.save({"part": "Announcements", "column": "Left"})  # changed, not made twice
		self.assertEqual(frappe.db.count("Workplace Personal Page", {"user": ME}), 1)
		as_user(ME, personal.reset)
		self.assertEqual(self.layout()["layout"], "SC Everyone")

	def test_nobody_reaches_the_page_of_another_through_the_document(self):
		self.save({"part": "My ToDo", "column": "Left"})
		doc = frappe.get_doc("Workplace Personal Page", {"user": ME})
		for ptype in ("read", "write", "delete"):
			self.assertFalse(doc.has_permission(ptype, user=MATE))
		self.assertFalse(doc.has_permission("write", user=ADMIN))

	def test_the_editor_starts_with_what_is_shown(self):
		make_layout(
			"SC Links",
			parts=[{"part": "Links", "column": "Right"}, {"part": "List", "column": "Left", "document_type": "User Type"}],
			links=[{"label": "Rules", "url": "/files/rules.pdf"}, {"label": "Types", "document_type": "User Type"}],
		)
		d = as_user(ME, personal.get_editor)
		self.assertEqual([p["part"] for p in d["parts"]], ["Links"])  # the list is of something ME may not read
		self.assertEqual([x["label"] for x in d["links"] if x["shown_in"] == "Links"], ["Rules"])
		self.assertTrue([x for x in d["links"] if x["shown_in"] == "Quick Actions"])
		doctypes = {x["value"] for x in d["choices"]["doctypes"]}
		self.assertIn("ToDo", doctypes)
		self.assertFalse({"User Type", "DocField", SETTINGS} & doctypes)
		sent = {k: json.dumps(d[k]) for k in ("parts", "links", "cards")}  # as the browser sends it
		as_user(ME, personal.save, **sent)
		self.assertEqual([p["part"] for p in self.layout()["parts"]], ["Links"])

	def test_list(self):
		self.todo("<b>Late</b>", date=add_days(nowdate(), -1))
		self.todo("Soon", date=add_days(nowdate(), 1))
		self.todo("Done", date=nowdate()).db_set("status", "Closed")
		self.todo("Not mine", user=MATE)
		self.save(listed(only_mine="allocated_to", sort_by="date", rows=1, list_filters=json.dumps([["ToDo", "status", "=", "Open"]])))
		found = self.rows()
		self.assertEqual([(r["title"], r["date"]) for r in found["rows"]], [("Late", add_days(nowdate(), -1))])
		self.assertEqual((found["total"], found["more"]), (2, False))
		self.save(listed(only_mine="allocated_to", sort_by="date", sort_descending=1))
		self.assertEqual(self.rows()["rows"][0]["title"], "Soon")

	def test_the_list_of_an_administrator_shows_each_person_their_own(self):
		self.todo("For me")
		self.todo("For mate", user=MATE)
		make_layout("SC List", parts=[listed(only_mine="allocated_to")])
		self.assertEqual([r["title"] for r in self.rows(ME)["rows"]], ["For me"])
		self.assertEqual([r["title"] for r in self.rows(MATE)["rows"]], ["For mate"])

	def test_assigned_to_me(self):
		doc = self.todo("Assigned", user=MATE)
		doc.db_set("_assign", json.dumps([ME]))
		self.todo("Other")
		self.save(listed(only_mine="_assign"), user=ME)
		names = [r["name"] for r in self.rows()["rows"]]
		self.assertNotIn("Other", names)
		self.assertTrue(set(names) <= {doc.name})

	def test_a_list_shows_only_what_the_person_may_read(self):
		add_event(MATE, f"{nowdate()} 22:00:00", f"{nowdate()} 22:30:00", subject="Private of mate")
		add_event(ME, f"{nowdate()} 21:00:00", f"{nowdate()} 21:30:00", subject="Mine")
		self.save(listed("Event", rows=20))
		titles = [r["title"] for r in self.rows()["rows"]]
		self.assertIn("Mine", titles)
		self.assertNotIn("Private of mate", titles)
		self.assertRaises(frappe.PermissionError, self.save, listed("User Type"))

	def test_lists_that_cannot_be_made(self):
		bad = (
			listed(None),
			listed("No Such Type"),
			listed("DocField"),
			listed(SETTINGS),
			listed(only_mine="description"),
			listed(sort_by="name`; drop table x"),
			listed(list_filters="not json"),
			listed(list_filters='{"status": "Open"}'),
			listed(list_filters=json.dumps([["ToDo", "no_such_field", "=", "1"]])),
			listed(list_filters=json.dumps([["User", "email", "like", "%"]])),
			listed(list_filters=json.dumps([["ToDo", "status", "= 1 or", "1"]])),
		)
		for part in bad:
			with self.assertRaises(frappe.ValidationError, msg=str(part)):
				as_user(ADMIN, personal.save, [part])

	def test_a_list_of_another_page_is_not_read(self):
		self.todo("Of mate", user=MATE)
		self.save(listed(), user=MATE)
		row = self.layout(MATE)["parts"][0]["row"]
		self.assertTrue(as_user(ME, home.get_part, "List", row=row)["failed"])

	def test_several_lists_but_one_of_each_other_part(self):
		self.save(listed(), listed(title="Second"))
		self.assertEqual([p["title"] for p in self.layout()["parts"]], [frappe._("ToDo"), "Second"])
		self.assertRaises(frappe.ValidationError, self.save, *[{"part": "My ToDo", "column": "Left"}] * 2)
		self.assertRaises(frappe.ValidationError, self.save, *[listed()] * 31)
		self.assertRaises(frappe.ValidationError, self.save)

	def test_links_of_ones_own_are_checked_too(self):
		part = {"part": "Links", "column": "Left"}
		link = {"label": "x", "shown_in": "Links"}
		self.assertRaises(frappe.ValidationError, self.save, part, links=[{**link, "url": "javascript:alert(1)"}])
		self.save(part, links=[{**link, "url": "https://example.com"}], cards=["No Such Card"])
		self.assertEqual(self.layout()["parts"][0]["items"][0]["url"], "https://example.com")

	def test_switched_off(self):
		self.save({"part": "My ToDo", "column": "Left"})
		frappe.db.set_single_value(SETTINGS, "allow_personal_pages", 0)
		d = self.layout()
		self.assertEqual((d["own"], d["can_change"]), (False, False))
		self.assertRaises(frappe.PermissionError, self.save, {"part": "My ToDo", "column": "Left"})
		self.assertRaises(frappe.PermissionError, as_user, ME, personal.get_editor)
		frappe.db.set_single_value(SETTINGS, "allow_personal_pages", 1)
		self.assertTrue(self.layout()["own"])  # kept

	def test_a_user_can_be_deleted(self):
		email = "sc-leaver@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": "Leaver", "send_welcome_email": 0, "roles": [{"role": "Desk User"}]}).insert()
		self.save({"part": "My ToDo", "column": "Left"}, user=email)
		frappe.delete_doc("User", email)
		self.assertFalse(frappe.db.exists("Workplace Personal Page", {"user": email}))

	def test_schedule_of_several_days(self):
		day = add_days(nowdate(), 6)
		add_event(ME, f"{day} 10:00:00", f"{day} 11:00:00", subject="Sixth")
		add_event(ME, f"{add_days(nowdate(), 1)} 00:00:00", f"{add_days(nowdate(), 2)} 00:00:00", subject="Two days", all_day=1)
		add_event(ME, f"{add_days(nowdate(), 7)} 10:00:00", f"{add_days(nowdate(), 7)} 11:00:00", subject="Too late")
		read = lambda period: as_user(ME, home.get_part, "Today's Schedule", period=period)["rows"]  # noqa: E731
		found = [(r["label"], str(r["day"])) for r in read("Next 7 Days")]
		self.assertEqual(found, [("Two days", add_days(nowdate(), 1)), ("Two days", add_days(nowdate(), 2)), ("Sixth", day)])
		self.assertEqual(read(""), [])
		last = getdate(get_last_day_of_week(nowdate()))
		self.assertTrue(all(getdate(r["day"]) <= last for r in read("This Week")))
		self.assertEqual("Sixth" in [r["label"] for r in read("This Week")], getdate(day) <= last)
