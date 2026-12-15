// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.query_reports["Employee Directory"] = {
	filters: [
		{ fieldname: "search", label: __("Name, department, extension or e-mail"), fieldtype: "Data" },
		{ fieldname: "department", label: __("Department"), fieldtype: "Data" },
		{ fieldname: "include_sub", label: __("Include Sub-departments"), fieldtype: "Check", default: 1 },
	],
};
