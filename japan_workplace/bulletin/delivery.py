# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Telling the audience (掲示の通知), in the background and without telling anyone twice.

`start` says from when people are to be told; `deliver` tells everyone who was not told since then, 200 at a time. Each
batch is committed together with the record of whom it reached, so a job that stops half-way goes on where it stopped:
the 5-minute job starts it again. The post itself does not wait for any of this."""

import frappe
from frappe.utils import now_datetime, today

from japan_workplace import notify
from japan_workplace.bulletin.audience import is_current, members

BATCH = 200
MESSAGES = {"Published": "New on the bulletin board: {0}", "Reminder": "You have not read this post yet: {0}"}


def link_to(name):
	return f"/desk/bulletin-board/{name}"


def start(doc, kind):
	doc.db_set({"notify_since": now_datetime(), "notify_kind": kind, "notify_done": 0}, update_modified=False)
	enqueue(doc.name)


def enqueue(name):
	frappe.enqueue(
		"japan_workplace.bulletin.delivery.deliver",
		post=name,
		job_id=f"jw-bulletin-{name}",
		deduplicate=True,
		enqueue_after_commit=True,
	)


def unread_members(doc):
	"""People of the audience who have not read it."""
	read = frappe.get_all("Bulletin Read Log", filters={"post": doc.name, "first_read_on": ("is", "set")}, pluck="user")
	return members(doc.audience_scope, doc.audience, doc.sender) - set(read)


def record(post, users, field, value):
	"""Write when each user read it or was told. One row per post and person, also when two requests come at once."""
	frappe.db.bulk_insert(
		"Bulletin Read Log",
		["name", "creation", "modified", "owner", "modified_by", "post", "user"],
		[(frappe.generate_hash(length=14), value, value, u, u, post, u) for u in users],
		ignore_duplicates=True,
	)
	log = frappe.qb.DocType("Bulletin Read Log")
	q = frappe.qb.update(log).set(log[field], value).where((log.post == post) & log.user.isin(list(users)))
	if field == "first_read_on":
		q = q.where(log.first_read_on.isnull())
	q.run()


def deliver(post):
	while True:
		# Locked until the commit, so that two jobs for the same post take turns.
		if not frappe.db.get_value("Bulletin Post", post, "name", for_update=True):
			return frappe.db.commit()
		doc = frappe.get_doc("Bulletin Post", post)
		told = []
		if not doc.notify_done and is_current(doc):
			told = frappe.get_all("Bulletin Read Log", filters={"post": post, "notified_on": (">=", doc.notify_since)}, pluck="user")
			told = sorted(unread_members(doc) - set(told))[:BATCH]
		if not told:
			doc.db_set("notify_done", 1, update_modified=False)
			return frappe.db.commit()
		message = MESSAGES[doc.notify_kind or "Published"]
		for user in told:
			frappe.db.savepoint("jw_bulletin")
			try:
				notify.add_log(doc, user, message, link=link_to(post), from_user=doc.sender)
			except Exception:
				# One person who cannot be told must not keep the others from being told, nor be tried for ever.
				frappe.db.rollback(save_point="jw_bulletin")
				frappe.log_error(f"Bulletin Post {post}: notification to {user} failed", reference_doctype=doc.doctype, reference_name=post)
		record(post, told, "notified_on", now_datetime())
		frappe.db.commit()
		if doc.important:
			notify.send_raven(told, message, doc, link=link_to(post))
			frappe.db.commit()


def run_schedule():
	"""Every 5 minutes: bring the status in line with the dates (reading does not depend on it) and tell the audience."""
	for name in frappe.get_all("Bulletin Post", filters={"status": "Scheduled", "publish_on": ("<=", now_datetime())}, pluck="name"):
		doc = frappe.get_doc("Bulletin Post", name, for_update=True)
		if doc.status == "Scheduled":
			doc.go_live()
		frappe.db.commit()
	# Frappe reads an empty date as the year 1 when it compares, so posts without a last day have to be left out.
	over = [["status", "=", "Published"], ["expires_on", "is", "set"], ["expires_on", "<", today()]]
	for name in frappe.get_all("Bulletin Post", filters=over, pluck="name"):
		frappe.db.set_value("Bulletin Post", name, "status", "Closed", update_modified=False)
	frappe.db.commit()
	for name in frappe.get_all("Bulletin Post", filters={"status": "Published", "notify_done": 0}, pluck="name"):
		enqueue(name)
	frappe.db.commit()
