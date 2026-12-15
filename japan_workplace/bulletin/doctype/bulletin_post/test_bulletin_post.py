# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import unittest
from unittest.mock import patch

import frappe
import frappe.client
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_to_date, now_datetime, today

from japan_workplace import org
from japan_workplace.bulletin import board, delivery
from japan_workplace.bulletin.audience import members
from japan_workplace.bulletin.doctype.bulletin_post import bulletin_post as bp
from japan_workplace.org import has_concurrent_posts
from japan_workplace.ringi.doctype.ringi.test_ringi import as_user
from japan_workplace.ringi.report.my_approval_tasks.my_approval_tasks import execute as my_tasks
from japan_workplace.schedule.test_schedule import ADMIN, FOREIGN, MATE, ME, THIRD
from japan_workplace.schedule.test_schedule_api import make_people

IGNORE_TEST_RECORD_DEPENDENCIES = ["User", "Role", "Department", "Employee", "Company", "Bulletin Category"]
OPEN, GUARDED, LIMITED = "BB Test Open", "BB Test Approved", "BB Test Writers"
ROLE = "BB Test Team"
SECRET = "人員計画の件"
READERS = (MATE, THIRD, FOREIGN)


def make_category(name, **kw):
	if frappe.db.exists("Bulletin Category", name):
		frappe.delete_doc("Bulletin Category", name, force=True)
	return frappe.get_doc({"doctype": "Bulletin Category", "category_name": name, **kw}).insert()


def make(user=ME, publish=True, audience=None, **kw):
	"""A post by `user`; audience: [(type, name[, include_sub])] or None for everyone."""

	def run():
		doc = frappe.get_doc(
			{
				"doctype": "Bulletin Post",
				"title": SECRET,
				"category": OPEN,
				"content": "<p>本文の中身</p>",
				"audience_scope": "Chosen" if audience is not None else "Everyone",
				"audience": [{"audience_type": a[0], "audience": a[1], "include_sub": a[2] if len(a) > 2 else 1} for a in audience or []],
				**kw,
			}
		).insert()
		if publish:
			bp.publish(doc.name)
		return frappe.get_doc("Bulletin Post", doc.name)

	return as_user(user, run)


def can_read(user, name):
	"""Every way to a post must give the same answer; returns it."""

	def ways():
		doc = frappe.get_doc("Bulletin Post", name)
		return {
			"document": bool(doc.has_permission("read")),
			"list": name in frappe.get_list("Bulletin Post", pluck="name", limit_page_length=0),
			"search": bool(frappe.get_list("Bulletin Post", filters={"title": ("like", f"%{doc.title}%"), "name": name}, limit_page_length=0)),
		}

	answers = as_user(user, ways)
	if len(set(answers.values())) != 1:
		raise AssertionError(f"{user}: {answers}")
	return answers["document"]


def who_can_read(post, users=READERS):
	return {u for u in users if can_read(u, post.name)}


def on_board(user, name, **kw):
	return next((p for p in as_user(user, board.get_board, limit=100, **kw)["posts"] if p.name == name), None)


def told(name, user=None):
	filters = {"document_type": "Bulletin Post", "document_name": name}
	return frappe.get_all("Notification Log", filters={**filters, **({"for_user": user} if user else {})}, pluck="for_user")



class BulletinTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_people(cls)
		if not frappe.db.exists("Role", ROLE):
			frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 1}).insert()
		frappe.get_doc("User", THIRD).add_roles(ROLE)
		for u in (ME, MATE, FOREIGN):
			frappe.get_doc("User", u).remove_roles(ROLE)
		cls.wipe()
		make_category(OPEN)
		make_category(GUARDED, requires_approval=1, approver=MATE)
		make_category(LIMITED, writers=[{"role": ROLE}])
		frappe.db.commit()

	@classmethod
	def wipe(cls):
		frappe.set_user("Administrator")
		frappe.db.delete("Approval Delegation", {"user": ("like", "sc-%")})
		names = frappe.get_all("Bulletin Post", filters={"category": ("like", "BB Test%")}, pluck="name") or [""]
		for doctype, field in (("Notification Log", "document_name"), ("ToDo", "reference_name"), ("Comment", "reference_name"), ("Approval Action", "reference_name")):
			frappe.db.delete(doctype, {field: ("in", names)})
		for name in frappe.get_all("File", filters={"attached_to_doctype": "Bulletin Post", "attached_to_name": ("in", names)}, pluck="name"):
			frappe.delete_doc("File", name, force=True)
		frappe.db.delete("Bulletin Read Log", {"post": ("in", names)})
		frappe.db.delete("Bulletin Audience", {"parent": ("in", names)})
		frappe.db.delete("Bulletin Post", {"name": ("in", names)})
		frappe.db.commit()

	def tearDown(self):
		self.wipe()

	@classmethod
	def tearDownClass(cls):
		cls.wipe()
		for c in (OPEN, GUARDED, LIMITED):
			frappe.delete_doc("Bulletin Category", c, force=True)
		frappe.db.commit()
		super().tearDownClass()


class TestAudience(BulletinTestCase):
	def test_who_can_read(self):
		# ME: section (below division), MATE: division, THIRD: other department, FOREIGN: another company, in the section
		for audience, expected in (
			(None, {MATE, THIRD, FOREIGN}),
			([("User", THIRD)], {THIRD}),
			([("Role", ROLE)], {THIRD}),
			([("Company", "RG Test Co")], {MATE, THIRD}),
			([("Department", self.division)], {MATE, FOREIGN}),
			([("Department", self.division, 0)], {MATE}),
			([("Department", self.section)], {FOREIGN}),
			([("Department", self.other), ("User", MATE)], {MATE, THIRD}),
			([("User", ADMIN)], set()),
		):
			with self.subTest(audience=audience):
				post = make(audience=audience)
				self.assertEqual(who_can_read(post), expected)
				# The people it is sent to are the people who can read it.
				self.assertEqual(members(post.audience_scope, post.audience, post.sender) & set(READERS), expected)
				self.assertEqual({u for u in READERS if on_board(u, post.name)}, expected)

	@unittest.skipUnless(has_concurrent_posts(), "japan_hr_compliance is not installed")
	def test_concurrent_post(self):
		post = make(audience=[("Department", self.other)])
		self.assertFalse(can_read(MATE, post.name))
		employee = frappe.db.get_value("Employee", {"user_id": MATE})
		cp = frappe.get_doc({"doctype": org.CONCURRENT_POST, "employee": employee, "department": self.other, "from_date": add_days(today(), -1)})
		cp.flags.ignore_mandatory = cp.flags.ignore_validate = True
		cp.insert(ignore_permissions=True)
		self.assertTrue(can_read(MATE, post.name))
		self.assertIn(MATE, members(post.audience_scope, post.audience))
		cp.db_set("to_date", add_days(today(), -1))
		self.assertFalse(can_read(MATE, post.name))
		cp.delete(ignore_permissions=True, force=True)

	def test_a_transfer_changes_who_can_read(self):
		post = make(audience=[("Department", self.other)])
		self.assertFalse(can_read(MATE, post.name))
		frappe.db.set_value("Employee", {"user_id": MATE}, "department", self.other)
		self.assertTrue(can_read(MATE, post.name))
		frappe.db.set_value("Employee", {"user_id": MATE}, "department", self.division)

	def test_not_out_yet(self):
		for post in (make(publish=False), make(publish_on=add_to_date(now_datetime(), hours=2))):
			self.assertEqual(who_can_read(post), set())
			self.assertTrue(can_read(ME, post.name))
			self.assertRaises(frappe.PermissionError, as_user, MATE, board.open_post, post.name)

	def test_dates_decide_even_when_the_job_does_not_run(self):
		post = make(publish_on=add_to_date(now_datetime(), hours=2), expires_on=add_days(today(), 3))
		self.assertEqual(post.status, "Scheduled")
		frappe.db.set_value("Bulletin Post", post.name, "publish_on", add_to_date(now_datetime(), minutes=-1))
		self.assertTrue(can_read(MATE, post.name))
		self.assertTrue(on_board(MATE, post.name))
		self.assertRaises(frappe.ValidationError, as_user, ME, bp.withdraw, post.name)  # they have seen it
		frappe.db.set_value("Bulletin Post", post.name, "expires_on", add_days(today(), -1))
		self.assertTrue(can_read(MATE, post.name))  # as a past post
		self.assertFalse(on_board(MATE, post.name))
		self.assertTrue(on_board(MATE, post.name, past=1))
		frappe.db.set_value("Bulletin Post", post.name, "expires_on", today())
		self.assertTrue(on_board(MATE, post.name))  # the last day counts

	def test_attachments_pictures_and_comments(self):
		post = make(audience=[("User", THIRD)], allow_comments=1, publish=False, content='<p>絵</p><img src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==">')
		attach = {"doctype": "File", "file_name": "bb-secret.txt", "content": b"secret", "attached_to_doctype": "Bulletin Post", "attached_to_name": post.name}
		self.assertRaises(frappe.ValidationError, as_user, ME, frappe.get_doc({**attach, "is_private": 0}).insert)
		as_user(ME, frappe.get_doc({**attach, "is_private": 1}).insert)
		as_user(ME, bp.publish, post.name)
		files = frappe.get_all("File", filters={"attached_to_name": post.name}, fields=["name", "is_private"])
		self.assertEqual([f.is_private for f in files], [1, 1])
		comment = frappe.get_doc({"doctype": "Comment", "comment_type": "Comment", "reference_doctype": "Bulletin Post", "reference_name": post.name, "content": "x"}).insert()
		for user, expected in ((THIRD, True), (MATE, False), (ME, True)):
			for f in files:
				self.assertEqual(as_user(user, lambda f=f: frappe.get_doc("File", f.name).is_downloadable()), expected, user)
			listed = as_user(user, frappe.get_list, "File", filters={"attached_to_name": post.name}, pluck="name")
			self.assertEqual(len(listed), 2 if expected else 0, user)
			self.assertEqual(bool(as_user(user, frappe.has_permission, "Bulletin Post", "read", post.name)), expected)
			self.assertEqual(bool(frappe.call("frappe.core.doctype.comment.comment.has_permission", comment, "read", user)), expected)
		self.assertEqual([a.file_name for a in as_user(THIRD, board.open_post, post.name)["attachments"]], ["bb-secret.txt"])
		self.assertRaises(frappe.PermissionError, as_user, MATE, frappe.get_doc({**attach, "file_name": "x.txt", "is_private": 1}).insert)

	def test_other_files_stay_in_the_list(self):
		mine = as_user(MATE, frappe.get_doc({"doctype": "File", "file_name": "bb-own.txt", "content": b"own", "is_private": 1}).insert)
		self.assertIn(mine.name, as_user(MATE, frappe.get_list, "File", pluck="name", limit_page_length=0))
		mine.delete(ignore_permissions=True)

	def test_global_search(self):
		from frappe.utils.global_search import search

		post = make(audience=[("User", THIRD)], title="bbuniqueword")
		frappe.db.sql("delete from __global_search where name = %s", post.name)
		frappe.db.sql("insert into __global_search (doctype, name, title, content) values ('Bulletin Post', %s, 'x', 'Subject : bbuniqueword')", post.name)
		frappe.db.commit()
		with patch("frappe.desk.doctype.global_search_settings.global_search_settings.get_doctypes_for_global_search", lambda: ["Bulletin Post"]):
			found = {u: [r.name for r in as_user(u, search, "bbuniqueword")] for u in (THIRD, MATE)}
		frappe.db.sql("delete from __global_search where name = %s", post.name)
		self.assertEqual(found, {THIRD: [post.name], MATE: []})

	def test_names_are_resolved_and_everyone_roles_refused(self):
		post = make(publish=False, audience=[("Department", "SC Division"), ("Department", self.division)])
		self.assertEqual([(a.audience, a.label) for a in post.audience], [(self.division, "SC Division")])
		self.assertRaises(frappe.ValidationError, make, publish=False, audience=[("Role", "Desk User")])
		self.assertRaises(frappe.ValidationError, make, publish=False, audience=[("Department", "SC 無い部署")])


class TestRights(BulletinTestCase):
	def test_readers_change_nothing(self):
		post = make()
		for right in ("write", "delete", "share", "submit"):
			self.assertFalse(as_user(MATE, frappe.has_permission, "Bulletin Post", right, post.name), right)
		for call in (bp.publish, bp.close, bp.withdraw, bp.remind, bp.mark_unread, bp.approve, board.get_readers):
			self.assertRaises(frappe.PermissionError, as_user, MATE, call, post.name)
		doc = frappe.get_doc("Bulletin Post", post.name)
		doc.title = "x"
		self.assertRaises(frappe.PermissionError, as_user, MATE, doc.save)
		doc.update({"sender": MATE, "owner": MATE, "status": "Draft", "first_published_on": None})  # as a forged request would
		self.assertRaises(frappe.PermissionError, as_user, MATE, doc.save)
		self.assertFalse(as_user(MATE, doc.has_permission, "delete"))

	def test_the_status_cannot_be_sent_with_a_save(self):
		post = make(publish=False, category=GUARDED, status="Published", approved_by=MATE, sender=MATE, publish_on=add_days(today(), -1))
		self.assertEqual((post.status, post.approved_by, post.sender), ("Draft", None, ME))
		post.update({"status": "Published", "approved_by": MATE, "sender": MATE, "first_published_on": now_datetime()})
		as_user(ME, post.save)  # ME is the sender in the database, so the save is allowed and the rest is ignored
		post.reload()
		self.assertEqual((post.status, post.approved_by, post.sender, post.first_published_on), ("Draft", None, ME, None))
		as_user(ME, frappe.client.set_value, "Bulletin Post", post.name, "status", "Published")
		self.assertEqual(frappe.db.get_value("Bulletin Post", post.name, "status"), "Draft")
		self.assertEqual(who_can_read(post), set())

	def test_categories_limit_who_can_post(self):
		self.assertRaises(frappe.PermissionError, make, category=LIMITED)
		self.assertEqual(make(user=THIRD, category=LIMITED).status, "Published")
		query = lambda: {r[0] for r in frappe.call("japan_workplace.bulletin.doctype.bulletin_category.bulletin_category.category_query", "Bulletin Category", "BB Test", "name", 0, 20, {})}  # noqa: E731
		self.assertEqual(as_user(ME, query), {OPEN, GUARDED})
		self.assertEqual(as_user(THIRD, query), {OPEN, GUARDED, LIMITED})
		post = make(publish=False)
		post.category = LIMITED
		self.assertRaises(frappe.PermissionError, as_user, ME, post.save)
		self.assertRaises(frappe.PermissionError, as_user, ME, frappe.get_doc({"doctype": "Bulletin Category", "category_name": "BB Test x"}).insert)

	def test_the_department_must_be_the_senders(self):
		self.assertEqual(make().sender_department, self.section)
		self.assertRaises(frappe.ValidationError, make, sender_department=self.other)

	def test_delete_and_close(self):
		draft = make(publish=False)
		as_user(ME, frappe.delete_doc, "Bulletin Post", draft.name)
		post = make()
		as_user(MATE, board.open_post, post.name)
		self.assertRaises(frappe.PermissionError, as_user, ME, frappe.delete_doc, "Bulletin Post", post.name)
		as_user(ME, bp.close, post.name)
		self.assertTrue(can_read(MATE, post.name))
		self.assertFalse(on_board(MATE, post.name))
		self.assertRaises(frappe.PermissionError, as_user, ME, frappe.delete_doc, "Bulletin Post", post.name)
		as_user(ME, bp.publish, post.name, add_days(today(), 5))
		self.assertTrue(on_board(MATE, post.name))
		frappe.delete_doc("Bulletin Post", post.name)
		self.assertFalse(frappe.db.exists("Bulletin Read Log", {"post": post.name}))

	def test_an_audience_is_needed_to_publish(self):
		for kw in ({"audience_scope": ""}, {"audience_scope": "Chosen"}):
			post = make(publish=False, **kw)
			self.assertRaises(frappe.ValidationError, as_user, ME, bp.publish, post.name)

	def test_dates(self):
		self.assertRaises(frappe.ValidationError, make, publish=False, expires_on=add_days(today(), -1))
		self.assertRaises(frappe.ValidationError, make, publish=False, publish_on=add_days(today(), 5), expires_on=add_days(today(), 3))
		post = make()
		post.publish_on = add_days(today(), 3)
		self.assertRaises(frappe.ValidationError, as_user, ME, post.save)
		later = make(publish_on=add_to_date(now_datetime(), hours=5))
		later.publish_on = add_to_date(now_datetime(), minutes=-5)
		as_user(ME, later.save)  # moved to now: it is out, and the audience is told
		later.reload()
		self.assertEqual((later.status, later.notify_done), ("Published", 0))

	def test_readers_do_not_get_the_history_of_the_draft(self):
		post = make(publish=False)
		post.content = "<p>公開しない下書き</p>"
		as_user(ME, post.save, ignore_version=False)
		post.content = "<p>公開する文</p>"
		as_user(ME, post.save, ignore_version=False)
		as_user(ME, bp.publish, post.name)
		versions = lambda: frappe.get_all("Version", filters={"docname": post.name}, pluck="data")  # noqa: E731
		self.assertEqual(versions(), [])
		post.reload()
		post.content = "<p>直した文</p>"
		as_user(ME, post.save, ignore_version=False)
		self.assertEqual(len(versions()), 1)
		self.assertNotIn("公開しない", versions()[0])
		frappe.db.delete("Version", {"docname": post.name})


class TestApproval(BulletinTestCase):
	def ask(self, **kw):
		return make(category=GUARDED, **kw)

	def test_approve(self):
		post = self.ask(audience=[("User", THIRD)])
		self.assertEqual(post.status, "Pending Approval")
		self.assertEqual(who_can_read(post), {MATE})  # the approver, not the audience
		self.assertEqual(frappe.get_all("ToDo", filters={"reference_name": post.name, "status": "Open"}, pluck="allocated_to"), [MATE])
		self.assertIn(post.name, [r["document"] for r in as_user(MATE, my_tasks, {})[1]])
		self.assertNotIn(post.name, [r["document"] for r in as_user(THIRD, my_tasks, {})[1]])
		self.assertFalse(as_user(ME, frappe.has_permission, "Bulletin Post", "write", post.name))
		for user in (ME, THIRD):
			self.assertRaises(frappe.PermissionError, as_user, user, bp.approve, post.name)
		as_user(MATE, bp.approve, post.name)
		post.reload()
		self.assertEqual((post.status, post.approved_by), ("Published", MATE))
		self.assertEqual(who_can_read(post), {MATE, THIRD})  # the approver can still read what they approved
		self.assertFalse(on_board(MATE, post.name))  # but it is not a post for them
		self.assertFalse(frappe.db.exists("ToDo", {"reference_name": post.name, "status": "Open"}))
		self.assertEqual(told(post.name, ME), [ME])

	def test_send_back_withdraw_and_the_wrong_version(self):
		post = self.ask()
		self.assertRaises(frappe.ValidationError, as_user, MATE, bp.send_back, post.name, " ")
		as_user(MATE, bp.send_back, post.name, "日付を入れてください")
		post.reload()
		self.assertEqual((post.status, post.return_reason), ("Draft", "日付を入れてください"))
		self.assertEqual(who_can_read(post), set())
		as_user(ME, bp.publish, post.name)
		seen = frappe.db.get_value("Bulletin Post", post.name, "modified")
		as_user(ME, bp.withdraw, post.name)
		self.assertRaises(frappe.PermissionError, as_user, MATE, bp.approve, post.name)
		post.reload()
		post.content = "<p>別の文</p>"
		as_user(ME, post.save)
		as_user(ME, bp.publish, post.name)
		self.assertRaises(frappe.TimestampMismatchError, as_user, MATE, bp.approve, post.name, str(seen))
		as_user(MATE, bp.approve, post.name, str(frappe.db.get_value("Bulletin Post", post.name, "modified")))
		self.assertIsNone(frappe.db.get_value("Bulletin Post", post.name, "return_reason"))

	def test_approved_but_not_out_yet_cannot_be_changed(self):
		post = self.ask(publish_on=add_to_date(now_datetime(), hours=3))
		as_user(MATE, bp.approve, post.name)
		post.reload()
		self.assertEqual(post.status, "Scheduled")
		post.content = "<p>承認していない文</p>"
		self.assertRaises(frappe.PermissionError, as_user, ME, post.save)
		as_user(ME, bp.withdraw, post.name)
		post.reload()
		self.assertEqual((post.status, post.approved_by), ("Draft", None))
		as_user(ME, bp.publish, post.name)
		self.assertEqual(frappe.db.get_value("Bulletin Post", post.name, "status"), "Pending Approval")

	def test_after_publishing(self):
		post = self.ask(audience=[("User", THIRD)])
		as_user(MATE, bp.approve, post.name)
		post.reload()
		post.content = "<p>直した文</p>"
		as_user(ME, post.save)
		self.assertTrue(any("変更" in s or "changed" in s for s in frappe.get_all("Notification Log", filters={"for_user": MATE, "document_name": post.name}, pluck="subject")))
		post.reload()
		post.update({"audience_scope": "Everyone"})
		self.assertRaises(frappe.ValidationError, as_user, ME, post.save)
		as_user(ME, bp.close, post.name)
		as_user(ME, bp.publish, post.name)  # again: it needs approval again
		self.assertEqual(frappe.db.get_value("Bulletin Post", post.name, "status"), "Pending Approval")

	def test_no_self_approval(self):
		post = self.ask(user=ADMIN)
		self.assertRaises(frappe.PermissionError, as_user, ADMIN, bp.approve, post.name)
		with patch.object(bp, "approvers_of", lambda *_a: set()), patch.object(bp.BulletinPost, "approvers", lambda *_a: set()):
			own = make(user=MATE, category=GUARDED, publish=False)
			self.assertRaises(frappe.ValidationError, as_user, MATE, bp.publish, own.name)

	def test_delegate(self):
		post = self.ask()
		self.assertFalse(can_read(THIRD, post.name))
		d = as_user(MATE, frappe.get_doc({"doctype": "Approval Delegation", "user": MATE, "delegate": THIRD, "from_date": today(), "to_date": today()}).insert)
		self.assertTrue(can_read(THIRD, post.name))
		self.assertEqual(set(frappe.get_all("ToDo", filters={"reference_name": post.name, "status": "Open"}, pluck="allocated_to")), {MATE, THIRD})
		rows = {r["document"]: r["task"] for r in as_user(THIRD, my_tasks, {})[1]}
		self.assertIn("delegate", rows[post.name])
		as_user(THIRD, bp.approve, post.name)
		self.assertEqual(frappe.db.get_value("Bulletin Post", post.name, "approved_by"), THIRD)
		d.delete(ignore_permissions=True)

	def test_approval_action(self):
		def act(user, action, name, comment=None):
			def run():
				doc = frappe.get_doc({"doctype": "Approval Action", "reference_doctype": "Bulletin Post", "reference_name": name, "action": action, "comment": comment}).insert()
				doc.submit()
				return doc

			return as_user(user, run)

		post = self.ask()
		for action in ("Reject", "Apply", "Withdraw", "Confirm Read"):
			self.assertRaises(frappe.ValidationError, act, MATE, action, post.name, "x")
		self.assertRaises(frappe.PermissionError, act, ME, "Approve", post.name)
		act(MATE, "Send Back", post.name, "直してください")
		self.assertEqual(frappe.db.get_value("Bulletin Post", post.name, "status"), "Draft")
		as_user(ME, bp.publish, post.name)
		self.assertEqual(act(MATE, "Approve", post.name).result, "Published")
		frappe.db.delete("Approval Action", {"reference_name": post.name})


class TestReadingAndTelling(BulletinTestCase):
	def test_opening_it_is_reading_it(self):
		post = make(audience=[("User", MATE), ("User", THIRD)])
		self.assertEqual(on_board(MATE, post.name).unread, 1)
		before = as_user(MATE, board.unread_count)
		as_user(MATE, board.open_post, post.name)
		first = frappe.db.get_value("Bulletin Read Log", {"post": post.name, "user": MATE}, "first_read_on")
		as_user(MATE, board.open_post, post.name)
		self.assertEqual(frappe.get_all("Bulletin Read Log", filters={"post": post.name}, pluck="first_read_on"), [first])
		self.assertEqual(on_board(MATE, post.name).unread, 0)
		self.assertEqual(as_user(MATE, board.unread_count), before - 1)
		as_user(ME, board.open_post, post.name)  # its sender
		as_user(ADMIN, board.open_post, post.name)  # a manager it is not for
		opened = as_user(ME, board.open_post, post.name)
		self.assertEqual(opened["readers"], {"read": 1, "total": 2})
		self.assertIsNone(as_user(MATE, board.open_post, post.name)["readers"])
		readers = as_user(ME, board.get_readers, post.name)
		self.assertEqual({g["department"]: (len(g["read"]), len(g["unread"])) for g in readers["groups"]}, {"SC Division": (1, 0), "SC Other": (0, 1)})
		as_user(ME, bp.mark_unread, post.name)
		self.assertEqual(on_board(MATE, post.name).unread, 1)

	def test_other_companies_are_only_counted(self):
		post = make(audience=[("User", MATE), ("User", FOREIGN)])
		readers = as_user(ME, board.get_readers, post.name)
		self.assertEqual(readers["other_companies"], {"read": 0, "unread": 1})
		self.assertEqual(sum(len(g["unread"]) for g in readers["groups"]), 1)
		self.assertEqual(readers["total"], 2)

	def test_everyone_is_told_once(self):
		post = make(audience=[("User", MATE), ("User", THIRD), ("User", FOREIGN)])
		with patch.object(delivery, "BATCH", 2):
			real = delivery.record

			def stop_after_first_batch(*a):
				real(*a)
				frappe.db.commit()
				raise RuntimeError

			with patch.object(delivery, "record", stop_after_first_batch):
				self.assertRaises(RuntimeError, delivery.deliver, post.name)
			frappe.db.rollback()
			self.assertEqual(len(told(post.name)), 2)
			delivery.deliver(post.name)
			delivery.deliver(post.name)
		self.assertEqual(sorted(told(post.name)), sorted([MATE, THIRD, FOREIGN]))
		self.assertEqual(frappe.db.get_value("Bulletin Post", post.name, "notify_done"), 1)
		self.assertEqual(frappe.db.get_value("Notification Log", {"document_name": post.name}, "link"), f"/desk/bulletin-board/{post.name}")

	def test_one_failure_does_not_stop_the_rest(self):
		post = make(audience=[("User", MATE), ("User", THIRD)])
		real = delivery.notify.add_log

		def fail(doc, user, *a, **kw):
			if user == MATE:
				raise ValueError("no")
			real(doc, user, *a, **kw)

		with patch.object(delivery.notify, "add_log", fail):
			delivery.deliver(post.name)
		self.assertEqual(told(post.name), [THIRD])

	def test_remind_those_who_have_not_read_it_once_a_day(self):
		post = make(audience=[("User", MATE), ("User", THIRD)])
		delivery.deliver(post.name)
		as_user(MATE, board.open_post, post.name)
		self.assertEqual(as_user(ME, bp.remind, post.name), 1)
		delivery.deliver(post.name)
		self.assertEqual((len(told(post.name, MATE)), len(told(post.name, THIRD))), (1, 2))
		self.assertRaises(frappe.ValidationError, as_user, ME, bp.remind, post.name)

	def test_without_notification(self):
		post = make(notify_on_publish=0)
		delivery.run_schedule()
		delivery.deliver(post.name)
		self.assertEqual(told(post.name), [])

	def test_the_5_minute_job_keeps_posts_without_a_last_day(self):
		post = make()
		last_day = make(expires_on=today())
		delivery.run_schedule()
		for p in (post, last_day):
			self.assertEqual(frappe.db.get_value("Bulletin Post", p.name, "status"), "Published")

	def test_the_5_minute_job(self):
		post = make(publish_on=add_to_date(now_datetime(), hours=2), expires_on=add_days(today(), 1))
		delivery.run_schedule()
		self.assertEqual(frappe.db.get_value("Bulletin Post", post.name, "status"), "Scheduled")
		frappe.db.set_value("Bulletin Post", post.name, "publish_on", add_to_date(now_datetime(), minutes=-3))
		with patch.object(delivery, "enqueue") as enqueue:
			delivery.run_schedule()
		self.assertIn(post.name, [c.args[0] for c in enqueue.call_args_list])
		self.assertEqual(frappe.db.get_value("Bulletin Post", post.name, ["status", "notify_done"]), ("Published", 0))
		frappe.db.set_value("Bulletin Post", post.name, "expires_on", add_days(today(), -1))
		delivery.run_schedule()
		self.assertEqual(frappe.db.get_value("Bulletin Post", post.name, "status"), "Closed")
		delivery.deliver(post.name)  # over before anyone was told: no one is
		self.assertEqual(told(post.name), [])

	def test_comments(self):
		def write(user, post):
			return as_user(user, frappe.call, "frappe.desk.form.utils.add_comment", reference_doctype="Bulletin Post", reference_name=post.name, content="<p>了解</p>", comment_email=user, comment_by=user)

		self.assertRaises(frappe.ValidationError, write, MATE, make())
		self.assertRaises(frappe.ValidationError, write, ME, make(publish=False, allow_comments=1))
		post = make(allow_comments=1, audience=[("User", MATE)])
		write(MATE, post)
		self.assertRaises(frappe.PermissionError, write, THIRD, post)
		self.assertEqual(len(as_user(MATE, board.open_post, post.name)["comments"]), 1)

	def test_board_order_search_and_paging(self):
		plain = make(title="普通のお知らせ")
		pinned = make(title="固定のお知らせ", pinned_until=add_days(today(), 1))
		frappe.db.set_value("Bulletin Post", pinned.name, "publish_on", add_days(now_datetime(), -9))
		ended = make(title="固定が終わった 100%", pinned_until=add_days(today(), -1))
		frappe.db.set_value("Bulletin Post", ended.name, "publish_on", add_days(now_datetime(), -8))
		titles = lambda **kw: [p.name for p in as_user(MATE, board.get_board, category=OPEN, **kw)["posts"]]  # noqa: E731
		self.assertEqual(titles(), [pinned.name, plain.name, ended.name])
		self.assertEqual(titles(search="本文 普通"), [plain.name])
		self.assertEqual(titles(search="100%"), [ended.name])
		self.assertEqual(titles(search="<p>"), [])
		first = as_user(MATE, board.get_board, category=OPEN, limit=2)
		self.assertEqual((len(first["posts"]), first["more"]), (2, True))
		self.assertEqual(titles(start=2, limit=2), [ended.name])
		category = next(c for c in first["categories"] if c["name"] == OPEN)
		self.assertEqual((category["posts"], category["unread"]), (3, 3))

	def test_choices_and_count(self):
		choices = as_user(ME, board.get_audience_choices)
		self.assertEqual(choices["companies"], ["RG Test Co"])
		self.assertIn(self.division, [d["value"] for d in choices["departments"]])
		self.assertNotIn("Desk User", [r["value"] for r in choices["roles"]])
		self.assertEqual(as_user(ME, board.count_audience, "Chosen", [{"audience_type": "Department", "audience": self.division, "include_sub": 1}]), 2)
