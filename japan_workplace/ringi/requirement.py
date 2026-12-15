# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Documents that need a decided ringi before they can be submitted (Ringi Requirement).

Hooked on before_submit of every doctype; the rules are cached, so doctypes without a rule cost one cache read.
"""

import frappe
from frappe import _
from frappe.utils import flt, fmt_money, get_link_to_form


def get_rules():
	rules = frappe.cache.get_value("ringi_requirements")
	if rules is None:
		rules = {}
		for r in frappe.get_all(
			"Ringi Requirement",
			filters={"enabled": 1},
			fields=["name", "document_type", "amount_field", "min_amount", "ringi_type"],
		):
			rules.setdefault(r.document_type, []).append(r)
		frappe.cache.set_value("ringi_requirements", rules)
	return rules


def rule_applies(rule, doc) -> bool:
	if not rule.get("amount_field"):
		return True
	return flt(doc.get(rule["amount_field"])) >= flt(rule.get("min_amount"))


def document_names(doc):
	"""The document and the documents it was amended from (a ringi decided for PO-0001 also covers PO-0001-1)."""
	names, current, meta = [doc.name], doc.get("amended_from"), frappe.get_meta(doc.doctype)
	while current and meta.has_field("amended_from") and current not in names:
		names.append(current)
		current = frappe.db.get_value(doc.doctype, current, "amended_from")
	return names


def find_decided_ringi(doc, ringi_type=None):
	filters = {"reference_doctype": doc.doctype, "reference_name": ("in", document_names(doc)), "status": "Decided"}
	if ringi_type:
		filters["ringi_type"] = ringi_type
	return frappe.db.get_value("Ringi", filters, "name", order_by="decided_on desc")


def check_on_submit(doc, method=None):
	if doc.doctype == "Ringi" or frappe.flags.in_install or frappe.flags.in_migrate:
		return
	for rule in get_rules().get(doc.doctype, []):
		if rule_applies(rule, doc) and not find_decided_ringi(doc, rule.get("ringi_type")):
			msg = _("{0} needs a decided ringi before it can be submitted.").format(_(doc.doctype))
			if rule.get("amount_field"):
				currency = doc.get("currency") or frappe.db.get_default("currency")
				msg += " " + _("(required from {0})").format(fmt_money(rule.get("min_amount"), currency=currency))
			pending = frappe.db.get_value(
				"Ringi", {"reference_doctype": doc.doctype, "reference_name": doc.name, "status": ("!=", "Withdrawn")}, ["name", "status"], as_dict=True
			)
			if pending:
				msg += "<br>" + _("Ringi {0} is {1}.").format(get_link_to_form("Ringi", pending.name), _(pending.status, context="Ringi"))
			frappe.throw(msg, title=_("Ringi required"))


def boot_session(bootinfo):
	"""Doctypes with a rule, so the form can offer "Create Ringi" (public/js/japan_workplace.bundle.js)."""
	if frappe.session.user == "Guest":
		return
	bootinfo.ringi_requirements = {dt: [dict(r) for r in rules] for dt, rules in get_rules().items()}


@frappe.whitelist()
def get_linked_ringis(doctype: str, name: str):
	"""Ringis for a document that the user can see (newest first)."""
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	return frappe.get_list(
		"Ringi",
		filters={"reference_doctype": doctype, "reference_name": ("in", document_names(doc))},
		fields=["name", "title", "status", "decided_on"],
		order_by="creation desc",
	)
