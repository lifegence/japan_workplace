# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""What the layouts of the personal page have in common: the one an administrator makes for a group of people
(Workplace Home Layout) and the one a person makes for themselves (Workplace Personal Page)."""

import json

import frappe
from frappe import _
from frappe.model import child_table_fields, default_fields, optional_fields

LIST = "List"  # the only part that may be there more than once
OPERATORS = {
	"=", "!=", ">", "<", ">=", "<=", "like", "not like", "in", "not in", "is", "between", "timespan",
	"descendants of", "descendants of (inclusive)", "not descendants of", "ancestors of", "not ancestors of",
}  # fmt: skip
MAX_FILTERS = 20
ASSIGNED = "_assign"


def can_be_listed(meta):
	return not (meta.istable or meta.issingle or meta.get("is_virtual"))


def filters_of(row):
	"""The conditions of a list as [doctype, field, operator, value]."""
	found = json.loads(row.list_filters or "[]")
	if not isinstance(found, list) or len(found) > MAX_FILTERS:
		raise ValueError
	out = []
	for f in found:
		if not isinstance(f, list) or len(f) < 4 or not all(isinstance(x, str) for x in f[:3]) or f[2].lower() not in OPERATORS:
			raise ValueError
		out.append(f[:4])
	return out


def person_fields(meta):
	"""Fields that can say "mine"."""
	return {"owner", ASSIGNED} | {f.fieldname for f in meta.get("fields", {"fieldtype": "Link", "options": "User"})}


class HomeLayout:
	"""Mixed into both DocTypes. They have the same tables: parts, links and cards."""

	def validate_layout(self):
		self.check_parts()
		for row in self.links:
			self.check_link(row)

	def check_parts(self):
		seen = set()
		for row in self.parts:
			if row.part == LIST:
				self.check_list(row)
			elif row.part in seen:
				frappe.throw(_("Row {0}: the part {1} is already there").format(row.idx, _(row.part, context="Workplace Home Part")))
			seen.add(row.part)

	def check_list(self, row):
		if not row.document_type or not frappe.db.exists("DocType", row.document_type):
			frappe.throw(_("Row {0}: choose what to list").format(row.idx))
		meta = frappe.get_meta(row.document_type)
		if not can_be_listed(meta):
			frappe.throw(_("Row {0}: {1} cannot be shown as a list").format(row.idx, _(row.document_type)))
		if row.only_mine and row.only_mine not in person_fields(meta):
			frappe.throw(_("Row {0}: {1} has no field {2}").format(row.idx, _(row.document_type), row.only_mine))
		if row.sort_by and row.sort_by not in ("creation", "modified") and not meta.has_field(row.sort_by):
			frappe.throw(_("Row {0}: {1} has no field {2}").format(row.idx, _(row.document_type), row.sort_by))
		try:
			filters = filters_of(row)
		except ValueError:
			frappe.throw(_("Row {0}: the conditions of the list cannot be read").format(row.idx))
		for doctype, field, *_rest in filters:
			known = doctype == row.document_type or doctype in {f.options for f in meta.get_table_fields()}
			if not known or not (
				field in (*default_fields, *optional_fields, *child_table_fields) or frappe.get_meta(doctype).has_field(field)
			):
				frappe.throw(_("Row {0}: {1} has no field {2}").format(row.idx, _(doctype), field))

	def check_link(self, row):
		row.url = (row.url or "").strip()
		if bool(row.url) == bool(row.document_type):
			frappe.throw(_("Row {0}: enter either a URL or a document type").format(row.idx))
		# No "javascript:", and no "//host", which looks like a page of this site and is not.
		if row.url and not (
			row.url.startswith(("https://", "http://")) or (row.url.startswith("/") and row.url[1:2] not in ("/", "\\"))
		):
			frappe.throw(_("Row {0}: the URL must start with https:// or /").format(row.idx))
