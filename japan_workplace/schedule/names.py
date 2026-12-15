# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""From the names people say to users and departments, for the reports the AI agent runs.

Ordinary employees cannot read Employee or Department, so the agent has no other way to learn that "Suzuki" is
suzuki@example.com. Only people the viewer may look at are found. A name that fits several people is never guessed:
the error lists them, so that the agent asks which one is meant.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import getdate, nowdate

from japan_workplace.schedule.api import search_people, visible_departments

MAX_LISTED = 10


class UnclearName(frappe.ValidationError):
	"""A name that fits no one, or several. The message lists who could be meant."""


def day_text(day):
	return f"{getdate(day)} ({_(getdate(day).strftime('%a'), context='Weekday')})"


def today_line(last=None):
	"""For the AI agent, which may take the wrong year for the current one and then finds nothing scheduled."""
	line = _("Today is {0}.").format(day_text(nowdate()))
	return f"{_('This period is in the past.')} {line}" if last and getdate(last) < getdate() else line


def as_answer(columns, problem):
	"""A report's answer to a request it cannot serve as given (a name that fits several people, a period that is over):
	no rows, and the reason as the message. An error would do for a person, but the AI agent takes it for a broken tool:
	it looks for the person with tools it may not use, or tells the user that the system is down."""
	frappe.clear_last_message()
	return columns, [], f"{problem}<br>{today_line()}"


def as_names(value):
	"""A list, a JSON list, or names separated by commas (also 、 and line breaks)."""
	if isinstance(value, str):
		text = value.strip()
		if text.startswith("["):
			try:
				value = json.loads(text)
			except ValueError:
				frappe.throw(_("Invalid list of users"))
		else:
			value = re.split(r"[,、，;\n]", text)
	if value and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
		frappe.throw(_("Invalid list of users"))
	return list(dict.fromkeys(v.strip() for v in value or [] if v.strip()))


def _plain(name):
	return re.sub(r"\s", "", name or "").lower()


def resolve_people(value):
	"""User IDs for user IDs or names. Raises one error that names everything unclear."""
	found, problems = [], []
	for name in as_names(value):
		people = search_people(name)
		exact = [p for p in people if name.lower() == p.value.lower()] or [p for p in people if _plain(p.label) == _plain(name)]
		# A department name finds everyone in it; here only the person's own name or address counts.
		people = exact or [p for p in people if _plain(name) in _plain(p.label) or name.lower() in p.value.lower()]
		if len(people) == 1:
			found.append(people[0].value)
		elif not people:
			problems.append(_("No one found for {0}.").format(name))
		else:
			listed = ", ".join(f"{p.label} / {p.description or '-'} ({p.value})" for p in people[:MAX_LISTED])
			problems.append(_("{0} fits several people: {1}.").format(name, listed))
	if problems:
		frappe.throw(frappe.utils.escape_html(" ".join(problems)), UnclearName, title=_("Which person?"))
	return list(dict.fromkeys(found))


def resolve_department(name):
	departments = visible_departments()
	for d in departments:
		if d["value"] == name:
			return name
	same = [d for d in departments if _plain(d["label"]) == _plain(name)]
	if len(same) == 1:
		return same[0]["value"]
	listed = ", ".join(d["value"] for d in (same or departments)[:50])
	frappe.throw(frappe.utils.escape_html(_("Choose one of these departments: {0}").format(listed)), UnclearName)
