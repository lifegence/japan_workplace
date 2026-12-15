# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""For the permission hooks of this app."""

import frappe


def stored(doc, *fields):
	"""The values the document has in the database.

	On a save, a submit and a cancel Frappe asks for the permission with the document as the browser sent it. A rule like
	"only the sender" must not read the sender from there: anyone could write their own name into it."""
	values = None if doc.is_new() else frappe.db.get_value(doc.doctype, doc.name, fields, as_dict=True)
	return values or frappe._dict({f: doc.get(f) for f in fields})


def has_app_permission():
	"""Whether to show the app to the user: to everyone who works in the desk. Frappe's own check_app_permission shows it
	to System Managers only."""
	return bool({"Desk User", "System Manager"} & set(frappe.get_roles()))
