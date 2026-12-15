// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.listview_settings["Circulation"] = {
	add_fields: ["status", "read_count", "recipient_count"],
	get_indicator(doc) {
		const colors = { Draft: "gray", Circulating: "orange", Completed: "green", Cancelled: "gray" };
		const label = doc.status === "Circulating" ? `${__("Circulating")} ${doc.read_count || 0}/${doc.recipient_count || 0}` : __(doc.status, null, "Circulation");
		return [label, colors[doc.status] || "gray", "status,=," + doc.status];
	},
};
