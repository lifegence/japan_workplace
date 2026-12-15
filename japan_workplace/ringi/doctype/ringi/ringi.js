// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

const RINGI_API = "japan_workplace.ringi.doctype.ringi.ringi.";

frappe.ui.form.on("Ringi", {
	ringi_type(frm) {
		follow_type(frm);
	},
	company(frm) {
		follow_type(frm);
	},
	setup(frm) {

		// Own department or that of a concurrent post active today (兼務).
		frm.set_query("department", () => ({
			query: RINGI_API + "department_query",
			filters: { applicant: frm.doc.applicant || frappe.session.user },
		}));
	},
	refresh(frm) {
		const editable = ["Draft", "Returned"].includes(frm.doc.status);
		const is_applicant = frm.doc.applicant === frappe.session.user || frm.is_new();
		// The steps grid is the route being prepared; it is editable only before the first application.
		frm.set_df_property("steps", "hidden", !(frm.doc.status === "Draft" && !frm.doc.current_round));
		frm.set_df_property("steps", "read_only", !(frm.doc.status === "Draft" && is_applicant));
		if (!frm.is_new() && (!editable || !is_applicant)) {
			// Only the applicant edits, and only in Draft or Returned; others act through the buttons.
			frm.set_read_only();
			frm.disable_save();
		}
		render_route(frm);
		render_values(frm);
		frm.set_df_property("amount", "read_only", frm.doc.use_items ? 1 : 0); // the total of the line items
		if (frm.is_new()) return;

		if (editable && is_applicant) {
			frm.add_custom_button(__("Build Route"), () => {
				const go = () =>
					frappe.call(RINGI_API + "build_route", { name: frm.doc.name }).then(() => frm.reload_doc());
				frm.is_dirty() ? frm.save().then(go) : go();
			});
			frm.page.set_primary_action(__("Apply", null, "Ringi"), () => {
				const go = () =>
					frappe
						.call({ method: RINGI_API + "apply", args: { name: frm.doc.name }, freeze: true })
						.then(() => frm.reload_doc());
				frm.is_dirty() ? frm.save().then(go) : go();
			});
		}
		const onload = frm.doc.__onload || {};
		if (onload.my_pending) {
			if (onload.on_behalf_of) {
				frm.dashboard.add_comment(__("You can act on behalf of {0} (delegation).", [onload.on_behalf_of]), "blue", true);
			}
			frm.page.set_primary_action(__("Approve"), () => act(frm, "approve", __("Approve"), false));
			frm.add_custom_button(__("Send Back"), () => act(frm, "send_back", __("Send Back"), true), __("Actions"));
			frm.add_custom_button(__("Reject"), () => act(frm, "reject", __("Reject"), true), __("Actions"));
		}
		if (onload.can_approve_ahead) {
			frm.dashboard.add_comment(
				__("Your step comes later. Approving now skips the steps before yours (approve ahead)."),
				"blue",
				true
			);
			frm.page.set_primary_action(__("Approve Ahead"), () => act(frm, "approve", __("Approve Ahead"), false));
		}
		if (onload.my_circulation) {
			frm.page.set_primary_action(__("Confirm Read"), () =>
				frappe.call(RINGI_API + "confirm_read", { name: frm.doc.name }).then(() => frm.reload_doc())
			);
		}
		if (frm.doc.status === "Decided" && (is_applicant || frappe.user.has_role(["Ringi Manager", "System Manager"]))) {
			frm.add_custom_button(__("Add to Circulation"), () => add_circulation(frm));
		}
		if (is_applicant && ["In Approval", "Returned"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Withdraw"), () =>
				frappe.confirm(__("Withdraw this ringi?"), () =>
					frappe.call(RINGI_API + "withdraw", { name: frm.doc.name }).then(() => frm.reload_doc())
				)
			);
		}
	},
});

function act(frm, method, title, comment_required) {
	const d = new frappe.ui.Dialog({
		title,
		fields: [{ fieldname: "comment", fieldtype: "Small Text", label: __("Comment"), reqd: comment_required ? 1 : 0 }],
		primary_action_label: title,
		primary_action(values) {
			d.hide();
			frappe
				.call({ method: RINGI_API + method, args: { name: frm.doc.name, comment: values.comment }, freeze: true })
				.then(() => frm.reload_doc());
		},
	});
	d.show();
}

function add_circulation(frm) {
	const d = new frappe.ui.Dialog({
		title: __("Add to Circulation"),
		fields: [
			{
				fieldname: "users",
				fieldtype: "MultiSelectList",
				label: __("Users"),
				reqd: 1,
				get_data: (txt) => frappe.db.get_link_options("User", txt, { enabled: 1, user_type: "System User" }),
			},
		],
		primary_action_label: __("Add"),
		primary_action(values) {
			d.hide();
			frappe
				.call(RINGI_API + "add_circulation", { name: frm.doc.name, users: values.users })
				.then(() => frm.reload_doc());
		},
	});
	d.show();
}

// The form of the type ------------------------------------------------------------------------------------

// Make the fields and documents those of the type, keeping what was filled in (the server does the same on saving).
async function follow_type(frm) {
	const kind = frm.doc.ringi_type ? await frappe.db.get_doc("Ringi Type", frm.doc.ringi_type) : null;
	const answers = Object.fromEntries((frm.doc.values || []).map((r) => [r.label, r.value]));
	const files = Object.fromEntries((frm.doc.attachments || []).map((r) => [r.label, r.file]));
	frm.clear_table("values");
	frm.clear_table("attachments");
	((kind && kind.fields) || []).forEach((f) =>
		frm.add_child("values", {
			label: f.label, fieldtype: f.fieldtype, options: f.options, reqd: f.reqd, description: f.description, value: answers[f.label],
		})
	);
	((kind && kind.attachments) || []).forEach((a) => frm.add_child("attachments", { label: a.label, required: a.required, file: files[a.label] }));
	frm.set_value("use_items", kind ? kind.use_items : 0);
	frm.refresh_fields();
	render_values(frm);
}

// Each field of the form as a control of its kind; the answer is kept as text in the row (Ringi Value).
function render_values(frm) {
	const wrapper = frm.get_field("values_html").$wrapper.empty();
	const rows = frm.doc.values || [];
	if (!rows.length) return;
	const editable = ["Draft", "Returned"].includes(frm.doc.status) && (frm.is_new() || frm.doc.applicant === frappe.session.user);
	const KINDS = { Data: "Data", Text: "Small Text", Number: "Float", Currency: "Currency", Date: "Date", Select: "Select", Check: "Check" };
	rows.forEach((row) => {
		const options = row.fieldtype === "Select" ? ["", ...(row.options || "").split("\n").map((c) => c.trim()).filter(Boolean)] : undefined;
		const control = frappe.ui.form.make_control({
			parent: $("<div>").appendTo(wrapper),
			df: {
				fieldtype: KINDS[row.fieldtype] || "Data",
				label: row.label,
				options,
				reqd: row.reqd,
				description: row.description,
				read_only: !editable,
				change() {
					const value = control.get_value();
					frappe.model.set_value(row.doctype, row.name, "value", value === null || value === undefined ? "" : String(value));
				},
			},
			render_input: true,
			only_input: false,
		});
		control.set_value(row.fieldtype === "Check" ? cint(row.value) : row.value || "");
		control.refresh();
	});
}

frappe.ui.form.on("Ringi Item", {
	qty: item_amount,
	rate: item_amount,
	items_remove: total_amount,
});

function item_amount(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	frappe.model.set_value(cdt, cdn, "amount", flt(row.qty) * flt(row.rate));
	total_amount(frm);
}

function total_amount(frm) {
	if (frm.doc.use_items && (frm.doc.items || []).length) {
		frm.set_value("amount", (frm.doc.items || []).reduce((sum, i) => sum + flt(i.amount), 0));
	}
}

function render_route(frm) {
	const wrapper = frm.get_field("route_html").$wrapper;
	const rows = (frm.doc.steps || []).filter((r) => cint(r.round) > 0);
	if (!rows.length) {
		wrapper.html(
			frm.doc.status === "Draft"
				? `<p class="text-muted">${__(
						"Build Route fills the steps from the route template. You can edit them before applying."
				  )}</p>`
				: ""
		);
		return;
	}
	const rounds = [...new Set(rows.map((r) => cint(r.round)))].sort((a, b) => b - a);
	const esc = frappe.utils.escape_html;
	let html = "";
	rounds.forEach((round, i) => {
		const list = rows.filter((r) => cint(r.round) === round).sort((a, b) => a.step_no - b.step_no || a.idx - b.idx);
		html += `<div class="ringi-round" style="margin-bottom: var(--margin-md)">
			<div class="text-muted small" style="margin-bottom: 4px">${__("Round {0}", [round])}${
			i === 0 ? "" : " (" + __("history") + ")"
		}</div>
			<table class="table table-bordered table-sm ringi-route" style="margin: 0"><thead><tr>
			<th style="width: 6%">${__("Step", null, "Ringi Step")}</th><th style="width: 12%">${__("Step Type")}</th>
			<th style="width: 22%">${__("Approver")}</th><th style="width: 12%">${__("Status")}</th>
			<th style="width: 18%">${__("Acted On")}</th><th>${__("Comment")}</th></tr></thead><tbody>`;
		list.forEach((r) => {
			const parallel = list.filter((x) => x.step_no === r.step_no).length > 1;
			// data-label: the heading of the column, shown before the value where the table is laid out as cards
			html += `<tr><td data-label="${__("Step", null, "Ringi Step")}">${r.step_no}${parallel ? " " + __(r.group_rule === "Any" ? "(any)" : "(all)") : ""}</td>
				<td data-label="${__("Step Type")}">${__(r.step_type)}</td>
				<td data-label="${__("Approver")}">${esc(r.approver_name || r.approver)}${
				r.on_behalf ? `<div class="small text-muted">${__("Delegate")}: ${esc(r.acted_by)}</div>` : ""
			}</td>
				<td data-label="${__("Status")}">${status_label(r)}</td>
				<td data-label="${__("Acted On")}">${r.acted_on ? frappe.datetime.str_to_user(r.acted_on) : ""}</td>
				<td data-label="${__("Comment")}">${esc(r.comment || "")}${
				r.note ? `<div class="small text-muted">${esc(r.note)}</div>` : ""
			}</td></tr>`;
		});
		html += "</tbody></table></div>";
	});
	wrapper.html(ROUTE_STYLE + html);
}

// On a phone the six columns do not fit: each step becomes a card of its own, with the headings beside the values.
const ROUTE_STYLE = `<style>
	@media (max-width: 767px) {
		.ringi-route thead { display: none; }
		.ringi-route, .ringi-route tbody, .ringi-route tr, .ringi-route td { display: block; width: 100%; }
		.ringi-route tr { border-bottom: 1px solid var(--border-color); padding: 4px 0; }
		.ringi-route td { border: 0 !important; display: flex; gap: 12px; padding: 2px 8px; }
		.ringi-route td::before { content: attr(data-label); flex: none; width: 5.5em; color: var(--text-muted); }
		.ringi-route td:empty { display: none; }
	}
</style>`;

function status_label(row) {
	const colors = { Pending: "orange", Approved: "green", Returned: "red", Rejected: "red", Skipped: "gray", Waiting: "gray", Read: "green" };
	const circulating = row.step_type === "Circulation" && row.status === "Pending";
	const text = circulating ? __("Circulating") : __(row.status, null, "Ringi Step");
	return `<span class="indicator-pill ${circulating ? "blue" : colors[row.status] || "gray"}">${text}</span>`;
}
