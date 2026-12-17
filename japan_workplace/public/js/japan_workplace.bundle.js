// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

// Forms of documents that need a ringi (Ringi Requirement): show the linked ringi and offer "Create Ringi".
$(document).on("form-refresh", (_e, frm) => {
	const rules = (frappe.boot.ringi_requirements || {})[frm.doctype];
	if (!rules || frm.is_new()) return;
	frappe
		.call("japan_workplace.ringi.requirement.get_linked_ringis", { doctype: frm.doctype, name: frm.doc.name })
		.then((r) => {
			const ringis = r.message || [];
			const latest = ringis[0];
			if (latest) {
				const color = { Decided: "green", "In Approval": "orange", Returned: "red", Rejected: "red" }[latest.status] || "gray";
				frm.dashboard.add_indicator(
					`${__("Ringi")}: ${latest.name} (${__(latest.status, null, "Ringi")})`,
					color
				);
			}
			const decided = ringis.some((x) => x.status === "Decided");
			const open = ringis.some((x) => ["Draft", "In Approval", "Returned"].includes(x.status));
			if (frm.doc.docstatus === 0 && !decided && !open) {
				frm.add_custom_button(
					__("Ringi"),
					() => {
						const rule = rules.find((x) => !x.amount_field || flt(frm.doc[x.amount_field]) >= flt(x.min_amount)) || rules[0];
						frappe.new_doc("Ringi", {
							title: frm.doc.title || `${__(frm.doctype)} ${frm.doc.name}`,
							ringi_type: rule.ringi_type || "",
							company: frm.doc.company || "",
							amount: rule.amount_field ? frm.doc[rule.amount_field] : 0,
							reference_doctype: frm.doctype,
							reference_name: frm.doc.name,
						});
					},
					__("Create")
				);
			}
			ringis.slice(0, 3).forEach((x) =>
				frm.add_custom_button(`${x.name}`, () => frappe.set_route("Form", "Ringi", x.name), __("Ringi"))
			);
		});
});

// Where I am now (所在): out, in a meeting... with where to and when back. Used by the home page and the directory.
frappe.provide("japan_workplace");
japan_workplace.whereabouts_dialog = (done) => {
	const api = "japan_workplace.workplace_portal.whereabouts.";
	frappe.xcall(api + "get_mine").then((mine) => {
		const dialog = new frappe.ui.Dialog({
			title: __("My Whereabouts"),
			fields: [
				{
					fieldtype: "Select",
					fieldname: "state",
					label: __("Where"),
					reqd: 1,
					options: ["Out", "In a Meeting", "Business Trip", "Working from Home", "Away from Desk"].map((v) => ({ value: v, label: __(v) })),
					default: (mine && mine.state) || "Out",
				},
				{ fieldtype: "Data", fieldname: "destination", label: __("Destination"), default: mine && mine.destination },
				{ fieldtype: "Datetime", fieldname: "back_at", label: __("Back At"), default: mine && mine.back_at },
				{ fieldtype: "Data", fieldname: "note", label: __("Note"), default: mine && mine.note },
			],
			primary_action_label: __("Save"),
			primary_action: (v) =>
				frappe.xcall(api + "set_mine", v).then((r) => {
					dialog.hide();
					frappe.show_alert({ message: r ? r.label : __("Saved"), indicator: "green" });
					done && done(r);
				}),
			secondary_action_label: mine ? __("I'm Back") : null,
			secondary_action: mine
				? () =>
						frappe.xcall(api + "clear_mine").then(() => {
							dialog.hide();
							frappe.show_alert({ message: __("Welcome back"), indicator: "green" });
							done && done(null);
						})
				: null,
		});
		dialog.show();
	});
};

// An event someone else put me in (参加者として追加された予定): it is an invitation until I accept it.
frappe.ui.form.on("Event", {
	refresh(frm) {
		const me = (frm.doc.event_participants || []).find((p) => p.email === frappe.session.user);
		if (frm.is_new() || !me || frm.doc.owner === frappe.session.user) return;
		const label = { Yes: __("Accepted", null, "Event Invitation"), Maybe: __("Maybe", null, "Event Invitation"), No: __("Declined", null, "Event Invitation") }[me.attending];
		frm.dashboard.set_headline_alert(label || __("You have not answered this invitation yet", null, "Event Invitation"), label ? "blue" : "yellow");
		[
			["Yes", __("Accept", null, "Event Invitation")],
			["Maybe", __("Maybe", null, "Event Invitation")],
			["No", __("Decline", null, "Event Invitation")],
		]
			.filter(([answer]) => answer !== me.attending)
			.forEach(([answer, text]) =>
				frm.add_custom_button(
					text,
					() =>
						frappe
							.xcall("japan_workplace.schedule.participants.respond", { event: frm.doc.name, attending: answer })
							.then(() => frm.reload_doc()),
					__("Reply", null, "Event Invitation")
				)
			);
	},
});
