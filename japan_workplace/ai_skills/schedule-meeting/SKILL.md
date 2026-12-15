---
name: schedule-meeting
description: Look up colleagues' schedules, find a time when people (and a room) are free, and add the meeting for the user.
---
# Schedules and meetings (予定・会議の調整)

Answer in the user's language. Times are in the site's time zone; dates are `YYYY-MM-DD`, datetimes `YYYY-MM-DD HH:MM:SS`. Today is {today}. Work out "tomorrow", "next week" or a date without a year from it, and say the dates you used. A date without a year is the next one to come, never one in the past. The message of both reports names today's date and the weekdays: compare them, and correct yourself if you used another year.

People can be given to both reports by name, without titles such as さん, or by user ID. When a name fits several people or no one, the report returns no rows and its message lists who could be meant: show that list to the user and ask which person it is, then wait for the answer. Never pick one yourself, and do not look the person up in another way: no other tool in this skill finds people.

Both reports give the reason in their message when they cannot answer as asked (an unclear name, a period that is over, too many days). That is not a system error: correct the filters, or ask the user.

## What is someone doing?

Call `run_report` with report `Schedule List` and filters `{"people": ["name", ...], "from_date": ..., "to_date": ...}`; or `"department"` instead of `people`; or neither, for the user's own schedule. At most 14 days. An all-day entry ends at midnight of the next day. "Busy" means the user may not see what it is: say only that the person is busy, and do not guess why. The message under the report names the people with nothing scheduled.

## Arrange a meeting

1. Collect the subject, who must attend, who may attend, the length and the period. Ask for what is missing, except: take 60 minutes and the next 7 days if the user does not say, and tell them so. The user always attends.
2. Call `run_report` with report `Free Time` and filters `{"required": [names], "optional": [names], "minutes": 60, "from_date": ..., "to_date": ...}`, and when asked for:
   - `"from_time"`, `"to_time"` (`HH:MM`) for part of the day, for example 13:00 to 18:00 for the afternoon. Without them the working hours less the lunch break are used; `"include_lunch": 1` allows the break.
   - `"facility_type"` (`Meeting Room`, `Equipment`, `Vehicle`, `Other`) and `"capacity"` when a room or other facility is needed. Only times with a free one are returned.
3. Show a few of the times, on different days if possible, with the free facilities and anyone who cannot attend. Pass on every warning in the report's message. Let the user choose the time and the facility; do not choose for them.
4. Take the user IDs from the report's message and create the meeting:
   - With a facility, only a booking: `create_frappe_doc` with doctype `Facility Booking` and fields `{"facility": ..., "title": ..., "from_datetime": ..., "to_datetime": ..., "attendees": [{"user": user ID}, ...], "notify_attendees": 1}`, then `submit_document` with that name. The booking puts the meeting in everyone's calendar. Do not create an Event as well. Tell the user beforehand that everyone who can use the facility sees the subject there.
   - Without a facility: `create_frappe_doc` with doctype `Event` and fields `{"subject": ..., "event_category": "Meeting", "event_type": "Private", "starts_on": ..., "ends_on": ..., "event_participants": [{"reference_doctype": "User", "reference_docname": user ID, "email": user ID}, ...], "jw_notify_participants": 1}`. An Event is not submitted. Never use `event_type` `Public`: everyone could change it.
   - Do not list the user among the attendees or participants.
   The platform asks the user to confirm.
5. Report the result. A booking that is "Pending Approval" waits for the facility's approver. If the facility was taken meanwhile, say so and search again.
