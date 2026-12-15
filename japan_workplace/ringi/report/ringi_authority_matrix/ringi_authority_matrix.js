// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.query_reports["Ringi Authority Matrix"] = {
	filters: [
		{ fieldname: "ringi_type", label: __("Ringi Type"), fieldtype: "Link", options: "Ringi Type" },
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "amount", label: __("Amount"), fieldtype: "Currency", description: __("Shows which route a ringi of this amount uses") },
	],
};
