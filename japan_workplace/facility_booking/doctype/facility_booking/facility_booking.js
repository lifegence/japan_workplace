// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.ui.form.on("Facility Booking", {
	refresh(frm) {
		if (frm.doc.__onload && frm.doc.__onload.can_approve) {
			frm.add_custom_button(__("Approve"), () => {
				frappe
					.call("japan_workplace.facility_booking.doctype.facility_booking.facility_booking.approve_booking", {
						name: frm.doc.name,
					})
					.then(() => frm.reload_doc());
			}).addClass("btn-primary");
			frm.add_custom_button(__("Reject"), () => {
				frappe.prompt(
					{ fieldname: "reason", fieldtype: "Small Text", label: __("Rejection Reason") },
					(values) => {
						frappe
							.call("japan_workplace.facility_booking.doctype.facility_booking.facility_booking.reject_booking", {
								name: frm.doc.name,
								reason: values.reason,
							})
							.then(() => frm.reload_doc());
					},
					__("Reject Booking"),
					__("Reject")
				);
			});
		}
		if (frm.doc.__onload && frm.doc.__onload.approval_by_ringi && frm.doc.docstatus === 1) {
			frappe
				.call("japan_workplace.ringi.requirement.get_linked_ringis", { doctype: frm.doctype, name: frm.doc.name })
				.then((r) => {
					const ringis = r.message || [];
					if (ringis.length) {
						frm.dashboard.add_comment(
							__("Approved by ringi {0} ({1})", [ringis[0].name, __(ringis[0].status, null, "Ringi")]),
							"blue",
							true
						);
						frm.add_custom_button(ringis[0].name, () => frappe.set_route("Form", "Ringi", ringis[0].name), __("Ringi"));
					}
					const open = ringis.some((x) => ["Draft", "In Approval", "Returned", "Decided"].includes(x.status));
					if (frm.doc.status === "Pending Approval" && !open && frm.doc.booked_by === frappe.session.user) {
						frm.dashboard.add_comment(__("This facility is approved by a ringi. Create a ringi about this booking."), "orange", true);
						frm.add_custom_button(__("Create Ringi"), () =>
							frappe.new_doc("Ringi", {
								title: `${frm.doc.title}（${frm.doc.facility}）`,
								ringi_type: frm.doc.__onload.ringi_type || "",
								company: frm.doc.company || "",
								reference_doctype: frm.doctype,
								reference_name: frm.doc.name,
							})
						).addClass("btn-primary");
					}
				});
		}
		const FB_API = "japan_workplace.facility_booking.doctype.facility_booking.facility_booking.";
		const mine = frm.doc.booked_by === frappe.session.user || frappe.user.has_role(["Facility Manager", "System Manager"]);
		if (frm.doc.docstatus === 1 && ["Pending Approval", "Approved"].includes(frm.doc.status) && mine) {
			frm.add_custom_button(__("Change Time"), () => {
				const d = new frappe.ui.Dialog({
					title: __("Change Time"),
					fields: [
						{ fieldname: "from_datetime", fieldtype: "Datetime", label: __("From"), reqd: 1, default: frm.doc.from_datetime },
						{ fieldname: "to_datetime", fieldtype: "Datetime", label: __("To"), reqd: 1, default: frm.doc.to_datetime },
						{ fieldname: "facility", fieldtype: "Link", options: "Facility", label: __("Facility"), default: frm.doc.facility },
					],
					primary_action_label: __("Change"),
					primary_action(v) {
						d.hide();
						frappe
							.call({ method: FB_API + "reschedule", args: { name: frm.doc.name, ...v }, freeze: true })
							.then((r) => frappe.set_route("Form", "Facility Booking", r.message));
					},
				});
				d.show();
			}, __("Actions"));
			frm.add_custom_button(__("Repeat"), () => {
				const d = new frappe.ui.Dialog({
					title: __("Repeat this booking"),
					fields: [
						{ fieldname: "frequency", fieldtype: "Select", label: __("Every"), options: [
							{ value: "Weekly", label: __("Week", null, "Facility Booking") }, { value: "Daily", label: __("Day", null, "Facility Booking") }, { value: "Monthly", label: __("Month", null, "Facility Booking") }],
							default: "Weekly", reqd: 1 },
						{ fieldname: "until", fieldtype: "Date", label: __("Until") },
						{ fieldname: "count", fieldtype: "Int", label: __("Or number of times") },
					],
					primary_action_label: __("Create"),
					primary_action(v) {
						d.hide();
						frappe.call({ method: FB_API + "create_repeats", args: { name: frm.doc.name, ...v }, freeze: true }).then((r) => {
							const m = r.message;
							let msg = __("{0} bookings created.", [m.created.length]);
							if (m.skipped.length) {
								msg += "<br>" + __("Skipped (not available):") + "<br>" + m.skipped.map((x) => frappe.datetime.str_to_user(x.from_datetime)).join("<br>");
							}
							frappe.msgprint(msg);
							frm.reload_doc();
						});
					},
				});
				d.show();
			}, __("Actions"));
		}
		if (frm.doc.docstatus === 1 && frm.doc.repeat_of && mine) {
			frm.add_custom_button(__("Cancel This and Following"), () =>
				frappe.confirm(__("Cancel this booking and the later bookings of the series?"), () =>
					frappe.call({ method: FB_API + "cancel_following", args: { name: frm.doc.name }, freeze: true }).then((r) => {
						frappe.show_alert(__("{0} bookings cancelled", [r.message.length]));
						frm.reload_doc();
					})
				), __("Actions"));
		}
		if (frm.doc.event) {
			frm.add_custom_button(__("Open Calendar Event"), () => frappe.set_route("Form", "Event", frm.doc.event));
		}
	},
	from_datetime(frm) {
		// Default to a one-hour slot.
		if (frm.doc.from_datetime && !frm.doc.to_datetime) {
			frm.set_value("to_datetime", frappe.datetime.add_minutes(frm.doc.from_datetime, 60));
		}
	},
});
