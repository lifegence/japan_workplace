# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""Occurrences of a repeating Event (繰り返しの予定) in a period.

Frappe expands repeating events inside `get_events`, for the calendar of one user, and offers no function to call.
The same rules are written here for the group schedule, and test_recurrence compares the two. They differ, on
purpose, in three places where the calendar leaves something out:

- an occurrence that began before the period and is still going on is included;
- monthly and longer repeats are counted from the first date, so a meeting on the 31st comes back to the 31st after
  a short month (the calendar stays on the 28th until the end of the displayed period);
- `repeat_till` is the last day on which an occurrence may begin, also when the period starts on that day.
"""

from datetime import date, datetime, time, timedelta

from frappe.utils import add_months, getdate

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = {"Monthly": 1, "Quarterly": 3, "Half Yearly": 6, "Yearly": 12}
DEFAULT_LENGTH = timedelta(hours=1)  # an event without an end, as the calendar draws it


def span(event):
	"""First start and end of the event. All-day events run from midnight to the midnight after the last day."""
	start, end = event.starts_on, event.ends_on
	if event.all_day:
		last = max((end or start).date(), start.date())
		return datetime.combine(start.date(), time.min), datetime.combine(last, time.min) + timedelta(days=1)
	if not end or end <= start:
		end = start + DEFAULT_LENGTH
	return start, end


def occurrences(event, start, end):
	"""(start, end) of every occurrence overlapping the period, in order."""
	first, first_end = span(event)
	if not event.repeat_this_event:
		return [(first, first_end)] if first < end and first_end > start else []

	length = first_end - first
	last_day = (end - timedelta(microseconds=1)).date()
	if event.repeat_till:
		last_day = min(last_day, getdate(event.repeat_till))
	found = []
	for day in _days(event, first.date(), (start - length).date(), last_day):
		begins = datetime.combine(day, first.time())
		if begins < end and begins + length > start:
			found.append((begins, begins + length))
	return found


def _days(event, first: date, from_day: date, last_day: date):
	if event.repeat_on in ("Daily", "Weekly"):
		day = max(first, from_day)
		while day <= last_day:
			if event.repeat_on == "Daily" or event.get(WEEKDAYS[day.weekday()]):
				yield day
			day += timedelta(days=1)
	elif step := MONTHS.get(event.repeat_on):
		passed = (from_day.year - first.year) * 12 + from_day.month - first.month
		n = max(passed // step - 1, 0)
		while (day := getdate(add_months(first, n * step))) <= last_day:
			if day >= from_day:
				yield day
			n += 1
