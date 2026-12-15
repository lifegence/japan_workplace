# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""決裁権限一覧: the approval route templates as a table (type, company, amount range, route, who decides).

With an amount (and type/company) in the filters, the template that a ringi would use is marked.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from japan_workplace.person_name import full_name
from japan_workplace.ringi.doctype.ringi.ringi import find_template


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"fieldname": "template", "label": _("Route Template"), "fieldtype": "Link", "options": "Ringi Route Template", "width": 180},
		{"fieldname": "ringi_type", "label": _("Ringi Type"), "fieldtype": "Link", "options": "Ringi Type", "width": 110},
		{"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 130},
		{"fieldname": "min_amount", "label": _("Amount From"), "fieldtype": "Currency", "width": 120},
		{"fieldname": "max_amount", "label": _("Amount Up To"), "fieldtype": "Currency", "width": 120},
		{"fieldname": "route", "label": _("Route"), "fieldtype": "Data", "width": 360},
		{"fieldname": "decided_by", "label": _("Decided By"), "fieldtype": "Data", "width": 150},
		{"fieldname": "circulation", "label": _("Circulation"), "fieldtype": "Data", "width": 150},
		{"fieldname": "priority", "label": _("Priority"), "fieldtype": "Int", "width": 70},
	]
	chosen = None
	if filters.get("amount") not in (None, ""):
		t = find_template(filters.get("ringi_type"), filters.get("company"), flt(filters.amount))
		chosen = t.name if t else None
		columns.insert(0, {"fieldname": "applies", "label": _("Applies"), "fieldtype": "Check", "width": 70})
	tfilters = {"disabled": 0}
	if filters.get("ringi_type"):
		tfilters["ringi_type"] = ("in", [filters.ringi_type, ""])
	if filters.get("company"):
		tfilters["company"] = ("in", [filters.company, ""])
	data = []
	for name in frappe.get_list("Ringi Route Template", filters=tfilters, pluck="name", order_by="ringi_type asc, min_amount asc"):
		t = frappe.get_doc("Ringi Route Template", name)
		steps = sorted(t.steps, key=lambda r: (cint(r.step_no), r.idx))
		approval = [r for r in steps if r.step_type != "Circulation"]
		groups = {}
		for r in approval:
			groups.setdefault(cint(r.step_no), []).append(r)
		route = " → ".join(
			f"{no} {_(rows[0].step_type)}：" + "・".join(describe(r) for r in rows)
			+ ("（" + _("any one") + "）" if (len(rows) > 1 or rows[0].approver_source == "Role") and rows[0].group_rule == "Any" else "")
			for no, rows in sorted(groups.items())
		)
		last = groups[max(groups)] if groups else []
		data.append(
			{
				"applies": 1 if chosen == t.name else 0,
				"template": t.name,
				"ringi_type": t.ringi_type,
				"company": t.company,
				"min_amount": t.min_amount,
				"max_amount": t.max_amount or None,
				"route": route,
				"decided_by": "・".join(describe(r) for r in last),
				"circulation": "・".join(describe(r) for r in steps if r.step_type == "Circulation"),
				"priority": t.priority,
			}
		)
	return columns, data


def describe(row):
	if row.approver_source == "User":
		return full_name(row.user) if row.user else ""
	if row.approver_source == "Role":
		return _(row.role) if row.role else ""
	if row.approver_source == "Department Head":
		return _("Department Head") if cint(row.level) <= 1 else _("Department Head ({0} levels up)").format(cint(row.level))
	return _("Superior") if cint(row.level) <= 1 else _("Superior ({0} levels up)").format(cint(row.level))
