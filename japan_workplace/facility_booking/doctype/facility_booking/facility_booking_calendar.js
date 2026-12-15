// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.views.calendar["Facility Booking"] = {
	field_map: {
		start: "from_datetime",
		end: "to_datetime",
		id: "name",
		title: "display_title",
		allDay: "all_day",
		color: "color",
	},
	filters: [
		{ fieldtype: "Link", fieldname: "facility", options: "Facility", label: __("Facility") },
	],
	options: {
		slotLabelFormat: "HH:mm",
		eventTimeFormat: { hour: "2-digit", minute: "2-digit", hour12: false },
	},
	get_events_method: "japan_workplace.facility_booking.doctype.facility_booking.facility_booking.get_events",
};
