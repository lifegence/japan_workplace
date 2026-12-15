---
name: facility-book
description: Find a free meeting room, piece of equipment or vehicle for a given time and book it for the user.
---
# Book a facility (施設予約)

Answer in the user's language. Times are in the site's time zone; datetimes are written as `YYYY-MM-DD HH:MM:SS`. Today is {today}; a date without a year is the next one to come. Say the full date, with the year, when you ask the user to choose.

1. Collect from the user: date and start/end time, what kind of facility (`facility_type`: Meeting Room, Equipment, Vehicle, Other), the number of people if it matters, and the purpose (`title`). Ask for anything missing.
2. Call `search_frappe_docs` on doctype `Facility` with filters `{"disabled": 0}` (and `facility_type`, and `capacity` >= people if given). Note each facility's `available_from`, `available_to`, `max_booking_hours` and `requires_approval`.
3. Call `search_frappe_docs` on doctype `Facility Booking` with filters `{"docstatus": 1, "status": ["in", ["Pending Approval", "Approved"]], "from_datetime": ["<", end], "to_datetime": [">", start]}`. A facility that appears there is taken for that time. Also leave out facilities whose available hours or maximum booking hours do not fit.
4. Show the free facilities and let the user choose. Do not choose for them when there is more than one.
5. Call `create_frappe_doc` with doctype `Facility Booking` and fields `{"facility": ..., "title": ..., "from_datetime": ..., "to_datetime": ...}` (and `attendees` rows `{"user": ...}` if the user named attendees). Then call `submit_document` with doctype `Facility Booking` and that name. The platform asks the user to confirm.
6. Report the result: "Approved" (it is in the calendar) or "Pending Approval" (the facility's approver has been asked). If the booking is refused because the slot was taken meanwhile, say so and offer the other free facilities.
