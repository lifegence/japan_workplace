// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.query_reports["Free Time"] = {
	filters: [
		{
			fieldname: "required",
			label: __("Required People"),
			fieldtype: "MultiSelectList",
			get_data: (txt) =>
				frappe
					.call("japan_workplace.schedule.api.search_people", { txt })
					.then((r) => (r.message || []).map((p) => ({ value: p.value, label: frappe.utils.escape_html(p.label || ""), description: frappe.utils.escape_html(p.description || "") }))),
		},
		{
			fieldname: "optional",
			label: __("Optional People"),
			fieldtype: "MultiSelectList",
			get_data: (txt) =>
				frappe
					.call("japan_workplace.schedule.api.search_people", { txt })
					.then((r) => (r.message || []).map((p) => ({ value: p.value, label: frappe.utils.escape_html(p.label || ""), description: frappe.utils.escape_html(p.description || "") }))),
		},
		{ fieldname: "minutes", label: __("Length (Minutes)"), fieldtype: "Int", default: 60 },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.add_days(frappe.datetime.get_today(), 6) },
		{ fieldname: "from_time", label: __("From Time"), fieldtype: "Time" },
		{ fieldname: "to_time", label: __("To Time"), fieldtype: "Time" },
		{ fieldname: "include_lunch", label: __("Include Lunch Break"), fieldtype: "Check" },
		{ fieldname: "facility_type", label: __("Facility Type"), fieldtype: "Select", options: ["", "Meeting Room", "Equipment", "Vehicle", "Other"] },
		{ fieldname: "capacity", label: __("Capacity"), fieldtype: "Int" },
	],
	// The grid prints text as HTML, and names and subjects are written by anyone.
	formatter: (value, row, column, data, default_formatter) =>
		default_formatter(column.fieldtype === "Data" && value ? frappe.utils.escape_html(value) : value, row, column, data),
};
