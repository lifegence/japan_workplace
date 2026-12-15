// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.ui.form.on("Facility", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Bookings Calendar"), () => {
			frappe.route_options = { facility: frm.doc.name };
			frappe.set_route("List", "Facility Booking", "Calendar", "default");
		});
		frm.add_custom_button(__("Facility Availability"), () => {
			frappe.route_options = { mode: "Week", facility: frm.doc.name };
			frappe.set_route("facility-availability");
		});
		frm.add_custom_button(__("New Booking"), () => {
			frappe.new_doc("Facility Booking", { facility: frm.doc.name });
		});
	},
});
