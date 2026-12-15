# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""What the tests need, whatever the site was set up with (its language, administrators and default company)."""

import frappe


def in_english(user):
	"""The tests compare the words of notifications, which are written in the language of the recipient."""
	frappe.db.set_value("User", user, "language", "en")
	frappe.clear_cache(user=user)


def make_role(role, members):
	"""A role that only the members hold: an administrator made later by the setup wizard is given every role."""
	if not frappe.db.exists("Role", role):
		frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert()
	for user in set(frappe.get_all("Has Role", filters={"role": role, "parenttype": "User"}, pluck="parent")) - set(members):
		frappe.db.delete("Has Role", {"role": role, "parenttype": "User", "parent": user})
		frappe.clear_cache(user=user)
