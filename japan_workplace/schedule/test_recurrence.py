# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

import random
from datetime import date, datetime, timedelta

import frappe
from frappe.desk.doctype.event.event import get_events
from frappe.tests import IntegrationTestCase

from japan_workplace.schedule.recurrence import WEEKDAYS, occurrences


def ev(starts, ends=None, repeat=None, till=None, days=(), all_day=0):
	return frappe._dict(
		starts_on=datetime.fromisoformat(starts),
		ends_on=datetime.fromisoformat(ends) if ends else None,
		all_day=all_day,
		repeat_this_event=int(bool(repeat)),
		repeat_on=repeat,
		repeat_till=date.fromisoformat(till) if till else None,
		**{d: int(d in days) for d in WEEKDAYS},
	)


def days(event, start, end):
	return [s.date().isoformat() for s, _e in occurrences(event, datetime.fromisoformat(start), datetime.fromisoformat(end))]


class TestRecurrence(IntegrationTestCase):
	def test_single(self):
		e = ev("2027-01-12 10:00", "2027-01-12 11:00")
		self.assertEqual(days(e, "2027-01-12", "2027-01-13"), ["2027-01-12"])
		self.assertEqual(days(e, "2027-01-12 11:00", "2027-01-13"), [])  # touching is not overlapping
		self.assertEqual(days(e, "2027-01-12 09:00", "2027-01-12 10:00"), [])

	def test_without_end_lasts_an_hour(self):
		[(s, e)] = occurrences(ev("2027-01-12 10:00"), datetime(2027, 1, 12), datetime(2027, 1, 13))
		self.assertEqual(e - s, timedelta(hours=1))

	def test_all_day(self):
		e = ev("2027-01-12 00:00", "2027-01-13 00:00", all_day=1)
		self.assertEqual(days(e, "2027-01-13 12:00", "2027-01-13 13:00"), ["2027-01-12"])
		self.assertEqual(days(e, "2027-01-14", "2027-01-15"), [])

	def test_weekly(self):
		e = ev("2027-01-04 10:00", "2027-01-04 11:00", "Weekly", days=("monday", "thursday"))
		self.assertEqual(days(e, "2027-01-11", "2027-01-18"), ["2027-01-11", "2027-01-14"])

	def test_last_day_counts(self):
		e = ev("2027-01-04 10:00", "2027-01-04 11:00", "Daily", till="2027-01-12")
		self.assertEqual(days(e, "2027-01-12", "2027-01-15"), ["2027-01-12"])

	def test_month_end(self):
		e = ev("2027-01-31 10:00", "2027-01-31 11:00", "Monthly")
		self.assertEqual(days(e, "2027-02-01", "2027-05-01"), ["2027-02-28", "2027-03-31", "2027-04-30"])
		self.assertEqual(days(ev("2024-02-29 10:00", None, "Yearly"), "2027-01-01", "2028-12-31"), ["2027-02-28", "2028-02-29"])

	def test_still_going_on(self):
		e = ev("2027-01-04 22:00", "2027-01-05 06:00", "Weekly", days=("monday",))
		self.assertEqual(days(e, "2027-01-12 00:00", "2027-01-12 09:00"), ["2027-01-11"])

	def test_same_as_the_calendar(self):
		"""Random repeating events, where the three documented differences do not apply."""
		rnd = random.Random(20261210)
		frappe.db.delete("Event", {"owner": "Administrator"})
		made = []
		for i in range(120):
			first = datetime(2026, 1, 1, 9) + timedelta(days=rnd.randrange(400), hours=rnd.randrange(8))
			first = first.replace(day=min(first.day, 28))
			repeat = rnd.choice(("Daily", "Weekly", "Monthly", "Quarterly", "Half Yearly", "Yearly"))
			till = (first + timedelta(days=rnd.randrange(400))).date() if rnd.random() < 0.5 else None
			doc = frappe.get_doc(
				{
					"doctype": "Event", "subject": f"R{i}", "event_type": "Private", "starts_on": first,
					"ends_on": first + timedelta(minutes=rnd.choice((30, 60, 120))), "repeat_this_event": 1, "repeat_on": repeat,
					"repeat_till": till, "status": "Open", **{d: rnd.randrange(2) for d in WEEKDAYS},
				}
			)  # fmt: skip
			doc.name = f"JW-REC-{i}"
			doc.owner = "Administrator"
			doc.db_insert()
			frappe.db.set_value("Event", doc.name, "owner", "Administrator")
			made.append(doc.name)
		rows = {n: frappe.db.get_value("Event", n, "*", as_dict=True) for n in made}
		compared = 0
		for _i in range(25):
			start = datetime(2026, 1, 1) + timedelta(days=rnd.randrange(700))
			end = start + timedelta(days=rnd.choice((1, 7, 14, 31)))
			theirs = {
				(e.name, e.starts_on, e.ends_on)
				for e in get_events(start.date(), (end - timedelta(days=1)).date())
				if e.name in rows and rows[e.name].repeat_till != start.date()
			}
			ours = {
				(n, s, e)
				for n, r in rows.items()
				if r.repeat_till != start.date()
				for s, e in occurrences(r, start, end)
			}
			self.assertEqual(ours, theirs, (start, end))
			compared += len(ours)
		self.assertGreater(compared, 1000)
