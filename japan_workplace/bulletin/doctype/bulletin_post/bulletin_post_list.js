// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.listview_settings["Bulletin Post"] = {
	add_fields: ["status", "important"],
	get_indicator(doc) {
		const colors = { Draft: "gray", "Pending Approval": "orange", Scheduled: "blue", Published: "green", Closed: "gray" };
		return [__(doc.status, null, "Bulletin Post"), colors[doc.status] || "gray", "status,=," + doc.status];
	},
	onload(list) {
		list.page.add_inner_button(__("Bulletin Board"), () => frappe.set_route("bulletin-board"));
	},
};
