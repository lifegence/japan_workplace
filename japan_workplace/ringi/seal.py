# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""The date seal (日付印) of an approver, drawn for the approval boxes of a printed ringi.

A round red seal in three bands, as the rubber date stamps used on paper ringis: the department above, the date in the
middle, the family name below. It is drawn from what is stored (who acted and when) and their department now, so it
cannot be pressed by anyone else; it is a picture of the approval record, not a signature.
"""

from markupsafe import Markup, escape

import frappe
from frappe.utils import getdate

RED = "#d11a2a"


def family_name(user, fallback=None):
	"""The family name: the Last Name of the user, else the first word of the name."""
	last = frappe.get_cached_value("User", user, "last_name") if user else None
	if last:
		return last.strip()
	name = (fallback or (frappe.get_cached_value("User", user, "full_name") if user else "") or user or "").replace("　", " ")
	return name.split(" ")[0] if name else ""


def department_of(user, department=None):
	"""The department name, without the company abbreviation ERPNext adds (営業部 - TB → 営業部)."""
	if not department and user:
		department = frappe.db.get_value("Employee", {"user_id": user, "status": "Active"}, "department")
	if not department:
		return ""
	return frappe.get_cached_value("Department", department, "department_name") or department.rsplit(" - ", 1)[0]


def _text(x, y, text, size, width):
	# lengthAdjust squeezes a long text into the band instead of letting it run out of the circle
	fit = f' textLength="{width}" lengthAdjust="spacingAndGlyphs"' if len(text) * size > width else ""
	return f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="middle"{fit}>{escape(text)}</text>'


def date_seal(user, on, name=None, department=None, size=64):
	"""An SVG date seal for `user`, dated `on`."""
	d = getdate(on)
	date = f"{d.year % 100:02d}.{d.month:02d}.{d.day:02d}"
	top, bottom = department_of(user, department), family_name(user, name)
	return Markup(
		f'<svg class="date-seal" xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 100 100" '
		f'role="img" aria-label="{escape(" ".join(filter(None, (top, date, bottom))))}">'
		f'<g fill="none" stroke="{RED}" stroke-width="3"><circle cx="50" cy="50" r="46"/>'
		f'<path d="M8 36 H92 M8 64 H92"/></g>'
		f'<g fill="{RED}" font-family="serif" font-weight="bold">'
		+ _text(50, 29, top, 14, 62)
		+ _text(50, 56, date, 15, 78)
		+ _text(50, 85, bottom, 18, 52)
		+ "</g></svg>"
	)
