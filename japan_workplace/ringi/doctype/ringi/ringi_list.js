// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.listview_settings["Ringi"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		const colors = {
			Draft: "gray",
			"In Approval": "orange",
			Returned: "red",
			Decided: "green",
			Rejected: "red",
			Withdrawn: "gray",
		};
		return [__(doc.status, null, "Ringi"), colors[doc.status] || "gray", "status,=," + doc.status];
	},
};
