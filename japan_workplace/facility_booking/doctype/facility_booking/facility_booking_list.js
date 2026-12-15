// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.listview_settings["Facility Booking"] = {
	add_fields: ["status"],
	onload(listview) {
		listview.page.add_inner_button(__("Facility Availability"), () => frappe.set_route("facility-availability"));
	},
	get_indicator(doc) {
		const colors = {
			Draft: "gray",
			"Pending Approval": "orange",
			Approved: "green",
			Rejected: "red",
			Cancelled: "gray",
		};
		return [__(doc.status, null, "Facility Booking"), colors[doc.status] || "gray", "status,=," + doc.status];
	},
};
