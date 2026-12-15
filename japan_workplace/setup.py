# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Custom fields this app adds to standard DocTypes (created on install and on every migrate)."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from japan_workplace.person_name import update_existing as update_existing_names

CUSTOM_FIELDS = {
	"Employee": [
		{
			"fieldname": "jw_extension",
			"fieldtype": "Data",
			"label": "Extension Number",
			"insert_after": "cell_number",
			"description": "Shown in the employee directory",
		},
		{
			"fieldname": "jw_work_mobile",
			"fieldtype": "Data",
			"options": "Phone",
			"label": "Work Mobile",
			"insert_after": "jw_extension",
			"description": "The company's phone. Shown in the employee directory, unlike Mobile",
		},
		{
			"fieldname": "jw_hide_from_directory",
			"fieldtype": "Check",
			"label": "Hide from the Directory",
			"insert_after": "jw_work_mobile",
		},
	],
	"Department": [
		{
			"fieldname": "department_head",
			"fieldtype": "Link",
			"label": "Department Head",
			"options": "Employee",
			"insert_after": "parent_department",
			"ignore_user_permissions": 1,
			"description": "Used by ringi routes (approver: Department Head) and by facilities managed by this department",
		}
	],
	"Event": [
		{
			"fieldname": "jw_visibility",
			"fieldtype": "Select",
			"label": "Shown to Colleagues",
			"options": "\nShow Title\nBusy Only",
			"insert_after": "event_type",
			"description": "In the group schedule. Empty: the default of Japan Workplace Settings. Participants always see the event.",
		},
		{
			"fieldname": "jw_show_as_free",
			"fieldtype": "Check",
			"label": "Show as Free",
			"insert_after": "jw_visibility",
			"description": "Do not count this event as busy when looking for a free time",
		},
		{
			"fieldname": "jw_notify_participants",
			"fieldtype": "Check",
			"label": "Share with Participants and Notify",
			"insert_after": "event_participants",
			"description": "Participants who are users get this event in their calendar and a notification when they are added",
		},
	],
}

# Frappe has no index to find the events of a person. Measured with 100,000 events: one person's day takes 6 ms
# instead of 109 ms. Two columns each, because a migration drops single-column indexes it does not know.
INDEXES = (
	("Event Participants", ["email", "parent"], "jw_email_parent"),
	("Event", ["owner", "starts_on"], "jw_owner_starts_on"),
)


# One row per post and person, also when the same person opens a post twice at the same moment.
UNIQUE = (("Bulletin Read Log", ["post", "user"], "jw_post_user"),)

# The first categories of the bulletin board, in the language of the site.
CATEGORIES = ("Announcements", "General Affairs", "Systems")


def before_migrate():
	"""Read the list of modules again. On a running site it is cached from before the update, and the migration then
	skips the DocTypes and pages of a module this version adds, without an error."""
	frappe.cache.delete_value("app_modules")
	frappe.client_cache.delete_value("installed_app_modules")
	frappe.setup_module_map(include_all_apps=False)


def after_migrate():
	create_custom_fields(CUSTOM_FIELDS, ignore_validate=True, update=True)
	for doctype, fields, name in INDEXES:
		frappe.db.add_index(doctype, fields, name)
	for doctype, fields, name in UNIQUE:
		frappe.db.add_unique(doctype, fields, name)
	set_new_settings()
	update_existing_names()
	add_first_categories()
	# Desktop icons are generated when an app is installed; sites that installed this app before it had an
	# icon get it here (idempotent, and only on sites whose desktop page is the icon grid).
	from frappe.utils.install import create_desktop_icons_for_app

	create_desktop_icons_for_app()


def set_new_settings():
	"""Give settings added by an update their default. Frappe fills defaults only when the settings are first made, so
	on a site that already has them a new field would stay empty (no working hours, no lunch break). A field that has
	been saved, even as empty, is left alone."""
	doctype = "Japan Workplace Settings"
	stored = set(frappe.db.sql_list("select field from `tabSingles` where doctype = %s", doctype))
	if not stored:
		return  # never saved: the defaults still apply
	for df in frappe.get_meta(doctype).fields:
		if df.default and df.fieldname not in stored:
			frappe.db.set_single_value(doctype, df.fieldname, df.default, update_modified=False)


def add_first_categories():
	if frappe.db.count("Bulletin Category"):
		return
	lang = frappe.db.get_single_value("System Settings", "language") or "en"
	for i, name in enumerate(CATEGORIES, 1):
		category = {"doctype": "Bulletin Category", "category_name": frappe._(name, lang=lang, context="Bulletin Category"), "sequence": i * 10}
		frappe.get_doc(category).insert(ignore_permissions=True, ignore_if_duplicate=True)


def translate_first_categories(args=None):
	"""When the setup wizard is done. On a new site the app is installed before its language is chosen, so the first
	categories were made in English."""
	lang = frappe.db.get_single_value("System Settings", "language") or "en"
	for name in CATEGORIES:
		translated = frappe._(name, lang=lang, context="Bulletin Category")
		if translated != name and frappe.db.exists("Bulletin Category", name) and not frappe.db.exists("Bulletin Category", translated):
			frappe.rename_doc("Bulletin Category", name, translated, force=True, show_alert=False)
