# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Notifications for ringis, facility bookings, circulations and the bulletin board.

- Approvers and circulation: the ToDo assignment already notifies them (bell and e-mail by their settings);
  a Raven direct message is added when Japan Workplace Settings enables it.
- Applicant: a notification (bell, e-mail by their settings) and the Raven message when the ringi is decided,
  sent back or rejected.
"""

import frappe
from frappe import _
from frappe.utils import get_url, get_url_to_form


def raven_enabled():
	if "raven" not in frappe.get_installed_apps():
		return False
	s = frappe.get_cached_doc("Japan Workplace Settings")
	return bool(s.notify_via_raven and s.raven_bot)


def in_lang(user, message, *args):
	"""The message in the recipient's language (not the language of the person who acted)."""
	from frappe.translate import get_user_lang

	return _(message, lang=get_user_lang(user)).format(*args)


def title_of(doc):
	return doc.get("title") or doc.get("subject") or doc.name


def send_raven(users, message, doc, link=None):
	if not users or not raven_enabled():
		return
	bot = frappe.get_doc("Raven Bot", frappe.get_cached_doc("Japan Workplace Settings").raven_bot)
	url = get_url(link) if link else get_url_to_form(doc.doctype, doc.name)
	link = f'<a href="{url}">{frappe.utils.escape_html(doc.name)}</a>'
	for user in sorted(set(users)):
		text = in_lang(user, message, title_of(doc))
		try:
			bot.send_direct_message(user, text=f"{frappe.utils.escape_html(text)}<br>{link}", link_doctype=doc.doctype, link_document=doc.name)
		except Exception:
			# A user who is not on Raven, or a Raven error, must not stop the approval itself.
			frappe.log_error(f"{doc.doctype} {doc.name}: Raven message to {user} failed", reference_doctype=doc.doctype, reference_name=doc.name)


def notify_assigned(doc, users, kind):
	send_raven(users, "Approve the ringi: {0}" if kind == "approve" else "Read the decided ringi: {0}", doc)


def notify_applicant(doc):
	messages = {
		"Decided": "Your ringi was decided: {0}",
		"Returned": "Your ringi was sent back: {0}",
		"Rejected": "Your ringi was rejected: {0}",
	}
	if doc.status in messages:
		notify_user(doc, doc.applicant, messages[doc.status])


def notify_user(doc, user, message, force=False):
	"""A notification (bell, e-mail by the user's settings) and the Raven message, in the user's language.

	The acting user is not notified of their own action unless `force` (a reminder of what to do next)."""
	if not user or (user == frappe.session.user and not force):
		return
	add_log(doc, user, message)
	send_raven([user], message, doc)


def add_log(doc, user, message, link=None, from_user=None):
	"""Only the notification (bell, e-mail by the user's settings). `link`: a page to open instead of the form."""
	frappe.get_doc(
		{
			"doctype": "Notification Log",
			"for_user": user,
			"type": "Alert",
			"document_type": doc.doctype,
			"document_name": doc.name,
			"subject": frappe.utils.escape_html(in_lang(user, message, title_of(doc))),
			"from_user": from_user or frappe.session.user,
			"link": link,
		}
	).insert(ignore_permissions=True)
