// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.query_reports["Schedule List"] = {
	filters: [
		{
			fieldname: "people",
			label: __("People"),
			fieldtype: "MultiSelectList",
			get_data: (txt) =>
				frappe
					.call("japan_workplace.schedule.api.search_people", { txt })
					.then((r) => (r.message || []).map((p) => ({ value: p.value, label: frappe.utils.escape_html(p.label || ""), description: frappe.utils.escape_html(p.description || "") }))),
		},
		{ fieldname: "department", label: __("Department"), fieldtype: "Data" },
		{ fieldname: "schedule_group", label: __("Schedule Group"), fieldtype: "Link", options: "Schedule Group" },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
	],
	// The grid prints text as HTML, and names and subjects are written by anyone.
	formatter: (value, row, column, data, default_formatter) =>
		default_formatter(column.fieldtype === "Data" && value ? frappe.utils.escape_html(value) : value, row, column, data),
};
