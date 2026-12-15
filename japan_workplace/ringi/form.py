# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""The form of a ringi, set by its type: the fields to fill in, line items and the documents to attach.

The type says what is asked; the ringi keeps a copy of the questions with the answers (Ringi Value), so that a ringi
reads the same after its type is changed. The copy follows the type while the ringi can still be edited.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

NUMBER_KINDS = ("Number", "Currency")


def sync(doc):
	"""Make the fields and documents of an editable ringi those of its type, keeping what was filled in."""
	kind = frappe.get_cached_doc("Ringi Type", doc.ringi_type) if doc.ringi_type else None
	if kind and kind.company and doc.company and kind.company != doc.company:
		frappe.throw(_("Ringi type {0} is for {1}").format(kind.name, kind.company))
	answers = {r.label: r.value for r in doc.get("values") or []}
	files = {r.label: r.file for r in doc.get("attachments") or []}
	doc.set("values", [])
	doc.set("attachments", [])
	for f in kind.get("fields") if kind else []:
		doc.append("values", {"label": f.label, "fieldtype": f.fieldtype, "options": f.options, "reqd": f.reqd,
			"description": f.description, "value": answers.get(f.label)})
	for a in kind.get("attachments") if kind else []:
		doc.append("attachments", {"label": a.label, "required": a.required, "file": files.get(a.label)})
	doc.use_items = cint(kind.use_items) if kind else 0
	if not doc.use_items:
		doc.set("items", [])


def check_values(doc):
	"""Each answer must be of its kind; the amount of line items is their total."""
	for r in doc.get("values") or []:
		value = (r.value or "").strip()
		r.value = value or None
		if not value:
			continue
		if r.fieldtype in NUMBER_KINDS:
			try:
				number = float(value.replace(",", ""))
			except ValueError:
				_bad(r)
			r.value = str(int(number)) if number == int(number) else str(number)
		elif r.fieldtype == "Date":
			try:
				r.value = str(getdate(value))
			except Exception:
				_bad(r)
		elif r.fieldtype == "Check":
			r.value = "1" if value in ("1", "true", "True", "Yes") else "0"
		elif r.fieldtype == "Select" and value not in choices(r):
			_bad(r)
	for item in doc.get("items") or []:
		if flt(item.qty) < 0 or flt(item.rate) < 0:
			frappe.throw(_("Row {0} of the line items: quantity and price cannot be negative").format(item.idx))
		item.amount = flt(item.qty) * flt(item.rate)
	if doc.use_items and doc.get("items"):
		doc.amount = sum(flt(i.amount) for i in doc.items)


def _bad(row):
	frappe.throw(_("{0}: {1} is not a valid value").format(row.label, row.value))


def choices(row):
	return [c.strip() for c in (row.options or "").split("\n") if c.strip()]


def check_complete(doc):
	"""Before applying: every required field filled in, every required document attached, the line items there."""
	missing = [r.label for r in doc.get("values") or [] if r.reqd and not r.value and r.fieldtype != "Check"]
	missing += [_("Attachment: {0}").format(r.label) for r in doc.get("attachments") or [] if r.required and not r.file]
	if doc.use_items and not doc.get("items"):
		missing.append(_("Line Items"))
	if missing:
		frappe.throw(_("Fill in before applying: {0}").format("、".join(missing)), title=_("Not complete"))


def signature(doc):
	"""What the form holds, to tell whether it was changed after the ringi was applied."""
	return (
		[(r.label, r.value) for r in doc.get("values") or []],
		[(i.item_name, i.specification, flt(i.qty), i.uom, flt(i.rate), i.note) for i in doc.get("items") or []],
		[(a.label, a.file) for a in doc.get("attachments") or []],
	)


def display(row):
	"""An answer as it is printed."""
	if not row.value:
		return ""
	if row.fieldtype == "Check":
		return _("Yes") if row.value == "1" else _("No")
	if row.fieldtype == "Date":
		return frappe.format_value(row.value, {"fieldtype": "Date"})
	if row.fieldtype == "Currency":
		return frappe.format_value(flt(row.value), {"fieldtype": "Currency"})
	if row.fieldtype == "Number":
		return frappe.format_value(flt(row.value), {"fieldtype": "Float"})
	return row.value
