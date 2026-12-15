# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""The personal page as a person arranges it for themselves (個人ページのカスタマイズ).

Everyone starts with the layout an administrator made, or the standard one. Saving a change makes a layout of one's own,
which is used from then on; going back to the standard deletes it. Nothing here takes a user as an argument: everyone
reads and changes only their own.
"""

import frappe
from frappe import _
from frappe.utils import cint

from japan_workplace.schedule.api import _check_role
from japan_workplace.workplace_portal.layout import LIST, can_be_listed

DOCTYPE = "Workplace Personal Page"
PART_FIELDS = ("part", "title", "column", "rows", "period", "document_type", "list_filters", "only_mine", "sort_by", "sort_descending")
LINK_FIELDS = ("label", "shown_in", "url", "document_type", "new_document", "icon")


def is_allowed():
	# Read as stored: on a site from before the setting it has no value yet, and the answer is yes.
	value = frappe.db.get_value("Singles", {"doctype": "Japan Workplace Settings", "field": "allow_personal_pages"}, "value", order_by=None)
	return value is None or bool(cint(value))


def page_of(user):
	if not is_allowed():
		return None
	name = frappe.db.get_value(DOCTYPE, {"user": user})
	return frappe.get_doc(DOCTYPE, name) if name else None


def _check_allowed():
	_check_role()
	if not is_allowed():
		frappe.throw(_("Changing the personal page is switched off on this site"), frappe.PermissionError)


@frappe.whitelist()
def get_editor():
	"""The page as it is now, to be changed, and what can be put on it."""
	from japan_workplace.workplace_portal import home

	_check_allowed()
	user = frappe.session.user
	doc = home.layout_of(user)
	if doc:
		parts = [{f: row.get(f) for f in PART_FIELDS} for row in doc.parts if row.part != LIST or home._may(row.document_type, user)]
		links = [{f: row.get(f) for f in LINK_FIELDS} for row in home._visible_links(doc.links, user)]
		cards = [c["name"] for c in home._cards(doc.cards, user)]
	else:
		parts = [{"part": part, "column": column, "rows": 5} for part, column in home.STANDARD]
		links, cards = [], []
	if not any(row["shown_in"] == "Quick Actions" for row in links):
		# Written out, so that adding one action does not take the standard ones away.
		links += [
			{"label": a["label"], "shown_in": "Quick Actions", "url": a["url"], "document_type": a["doctype"], "new_document": int(a["new"]), "icon": a["icon"]}
			for a in home._standard_actions(user)
		]
	return {
		"parts": [p for p in parts if home._is_available(p["part"])],
		"links": links,
		"cards": cards,
		"own": bool(page_of(user)),
		"choices": {
			"doctypes": get_doctypes(),
			"cards": _readable_cards(user),
			"parts": [p for p in frappe.get_meta("Workplace Home Part").get_field("part").options.split("\n") if home._is_available(p)],
		},
	}


@frappe.whitelist()
def get_doctypes():
	"""The kinds of document the person can make a list of."""
	_check_role()
	known = frappe.get_all("DocType", {"istable": 0, "issingle": 0}, pluck="name")
	names = set(known) & set(frappe.permissions.get_doctypes_with_read(frappe.session.user))
	found = [{"value": name, "label": _(name)} for name in names if can_be_listed(frappe.get_meta(name))]
	return sorted(found, key=lambda d: d["label"])  # so that 稟議 comes before 稟議の種類 in the search


def _readable_cards(user):
	from japan_workplace.workplace_portal import home

	# Asked for as the person: Frappe leaves out the cards that are not public or not for them.
	names = frappe.get_list("Number Card", pluck="name", limit=200) if frappe.has_permission("Number Card", "read") else []
	return home._cards([frappe._dict(number_card=n) for n in names], user)


def _rows(value):
	"""The browser sends a table as JSON."""
	value = frappe.parse_json(value) or []
	if not isinstance(value, list):
		frappe.throw(_("Invalid value"))
	return value


@frappe.whitelist(methods=["POST"])
def save(parts: str | list, links: str | list | None = None, cards: str | list | None = None):
	_check_allowed()
	parts, links, cards = (_rows(x) for x in (parts, links, cards))
	user = frappe.session.user
	name = frappe.db.get_value(DOCTYPE, {"user": user}, for_update=True)
	doc = frappe.get_doc(DOCTYPE, name) if name else frappe.new_doc(DOCTYPE, user=user)
	doc.set("parts", [{f: p.get(f) for f in PART_FIELDS} for p in parts if isinstance(p, dict)])
	doc.set("links", [{f: p.get(f) for f in LINK_FIELDS} for p in links if isinstance(p, dict)])
	# A card that was deleted in the meantime must not keep the page from being saved.
	doc.set("cards", [{"number_card": c} for c in cards if isinstance(c, str) and frappe.db.exists("Number Card", c)])
	doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def reset():
	"""Back to the layout of the administrator, or the standard one."""
	_check_role()
	forget(frappe.session.user)


def forget(user):
	for name in frappe.get_all(DOCTYPE, {"user": user}, pluck="name"):
		frappe.delete_doc(DOCTYPE, name, ignore_permissions=True, delete_permanently=True)


def on_user_deleted(doc, method=None):
	forget(doc.name)
