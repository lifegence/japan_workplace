// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.ui.form.on("Phone Message", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.for_user !== frappe.session.user) return;
		if (frm.doc.taken_by !== frappe.session.user) {
			frm.disable_save(); // what was said is kept as the one who took it wrote it
			frm.set_read_only();
		}
		const mark = (status) =>
			frappe
				.xcall("japan_workplace.workplace_portal.doctype.phone_message.phone_message.mark", { name: frm.doc.name, status })
				.then(() => frm.reload_doc());
		if (frm.doc.status === "Unread") return mark("Opened"); // opened by the person it is for
		if (frm.doc.status === "Opened") {
			frm.add_custom_button(__("Mark as Done"), () => mark("Done")).addClass("btn-primary");
			frm.add_custom_button(__("Mark as Unread"), () => mark("Unread"));
		}
		if (frm.doc.status === "Done") frm.add_custom_button(__("Not Done Yet"), () => mark("Opened"));
		if (frm.doc.phone) frm.add_custom_button(__("Call"), () => (window.location.href = `tel:${frm.doc.phone.replace(/[^\d+#*]/g, "")}`));
	},
});
