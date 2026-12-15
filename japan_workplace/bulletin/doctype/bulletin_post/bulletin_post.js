// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

const BB_POST = "japan_workplace.bulletin.doctype.bulletin_post.bulletin_post.";
const BB_BOARD = "japan_workplace.bulletin.board.";
const bb_esc = (s) => frappe.utils.escape_html(String(s === null || s === undefined ? "" : s));

frappe.ui.form.on("Bulletin Post", {
	setup(frm) {
		frm.set_query("category", () => ({ query: "japan_workplace.bulletin.doctype.bulletin_category.bulletin_category.category_query" }));
		frm.set_query("sender_department", () => ({ query: BB_POST + "department_query" }));
	},

	refresh(frm) {
		const doc = frm.doc;
		const o = doc.__onload || {};
		const can_write = frm.is_new() || !!o.can_write;
		// The right to write depends on the status, which the desk does not know of. The status itself is beside the title.
		if (!can_write) {
			frm.set_read_only();
			frm.refresh_fields();
			frm.disable_save();
		}
		frm.toggle_display("status", false);
		// Rows come from the picker: ordinary employees may not search the departments and roles.
		frm.set_df_property("audience", "cannot_add_rows", true);
		frm.fields_dict.audience.grid.update_docfield_property("include_sub", "read_only", can_write ? 0 : 1);
		if (frm.is_new()) {
			frm.trigger("audience_buttons");
			return;
		}
		if (!o.can_manage && !o.can_approve && ["Scheduled", "Published", "Closed"].includes(doc.status) && doc.approved_by !== frappe.session.user) {
			// A reader: the board is where a post is read, and where reading it is recorded.
			frappe.set_route("bulletin-board", doc.name);
			return;
		}
		if (doc.return_reason && doc.status === "Draft") frm.dashboard.add_comment(__("Sent back: {0}", [bb_esc(doc.return_reason)]), "orange", true);
		const act = (method, args, message) =>
			frappe.call({ method: BB_POST + method, args: { name: doc.name, ...args }, freeze: true }).then((r) => {
				if (r.exc) return;
				message && frappe.show_alert({ message: typeof message === "function" ? message(r.message) : message, indicator: "green" });
				// Once it is sent back, its approver can no longer open it.
				return method === "send_back" ? frappe.set_route("query-report", "My Approval Tasks") : frm.reload_doc();
			});
		frm.trigger("audience_buttons");
		if (o.can_approve) {
			frm.page.set_primary_action(__("Approve"), () =>
				frappe.confirm(__("Approve this post? It is published at its time, or now if that has passed."), () =>
					act("approve", { seen: doc.modified }, __("Approved", null, "Bulletin Post"))
				)
			);
			frm.add_custom_button(__("Send Back"), () =>
				frappe.prompt({ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 }, (v) => act("send_back", { reason: v.reason }), __("Send Back"), __("Send Back"))
			);
		}
		if (!o.can_manage) return;
		if (doc.status === "Draft") {
			const label = o.requires_approval ? __("Ask for Approval") : __("Publish");
			const button = frm.add_custom_button(label, () => frm.events.confirm_publish(frm, act));
			button.removeClass("btn-default").addClass("btn-primary");
		}
		if (doc.status === "Pending Approval" || doc.status === "Scheduled") frm.add_custom_button(__("Withdraw"), () => act("withdraw"));
		if (doc.status === "Published") {
			frm.add_custom_button(__("Close the Post"), () =>
				frappe.confirm(__("Close this post? It moves to the past posts, where its audience can still read it."), () => act("close"))
			);
			if (o.is_current) {
				frm.add_custom_button(
					__("Mark as Unread for Everyone"),
					() =>
						frappe.prompt(
							{ fieldname: "tell", fieldtype: "Check", label: __("Notify them again") },
							(v) => act("mark_unread", { tell: v.tell ? 1 : 0 }, __("It is unread for everyone again")),
							__("Mark as Unread for Everyone"),
							__("Mark as Unread")
						),
					__("Actions")
				);
			}
		}
		if (doc.status === "Closed") {
			frm.add_custom_button(__("Publish Again"), () =>
				frappe.prompt(
					{ fieldname: "expires_on", fieldtype: "Date", label: __("Show Until"), description: __("Empty: until you close it") },
					(v) => act("publish", { expires_on: v.expires_on || null }),
					__("Publish Again"),
					o.requires_approval ? __("Ask for Approval") : __("Publish")
				)
			);
		}
		if (["Published", "Closed"].includes(doc.status)) {
			frm.add_custom_button(__("Show on the Board"), () => frappe.set_route("bulletin-board", doc.name));
		}
		frm.add_custom_button(__("Circulation with This Content"), () => frm.events.make_circulation(frm), __("Actions"));
	},

	confirm_publish(frm, act) {
		const go = () =>
			frappe.call(BB_BOARD + "count_audience", { scope: frm.doc.audience_scope, rows: JSON.stringify(frm.doc.audience || []) }).then((r) => {
				const doc = frm.doc;
				if (!doc.audience_scope) return frappe.msgprint(__("Choose who can read it"));
				const who = doc.audience_scope === "Everyone" ? __("Everyone") : (doc.audience || []).map((a) => a.label || a.audience).join(", ");
				const later = doc.publish_on && doc.publish_on > frappe.datetime.now_datetime();
				const lines = [
					`${__("Audience")}：${bb_esc(who)}（${__("{0} people", [r.message])}）`,
					`${__("Publish On")}：${later ? bb_esc(frappe.datetime.str_to_user(doc.publish_on)) : __("Now")}`,
				];
				if (doc.expires_on) lines.push(`${__("Show Until")}：${bb_esc(frappe.datetime.str_to_user(doc.expires_on))}`);
				if (doc.__onload.requires_approval) lines.push(__("It is shown after an approver approves it."));
				frappe.confirm(lines.join("<br>"), () =>
					act("publish", {}, (s) => ({ "Pending Approval": __("Asked for approval"), Scheduled: __("It will be published at its time") }[s] || __("Published", null, "Bulletin Post Action")))
				);
			});
		frm.is_dirty() ? frm.save().then(go) : go();
	},

	audience_buttons(frm) {
		const can_edit = frm.is_new() || (frm.doc.__onload && frm.doc.__onload.can_write);
		const grid = frm.fields_dict.audience.grid;
		grid.wrapper.find(".bb-audience-add").remove();
		if (can_edit) {
			$(`<button type="button" class="btn btn-xs btn-secondary bb-audience-add" style="margin-top:var(--margin-xs)">${__("Add to the Audience")}</button>`)
				.appendTo(grid.wrapper)
				.on("click", () => frm.events.pick_audience(frm));
		}
		frm.add_custom_button(__("Preview"), () => frm.events.preview(frm));
		frm.trigger("show_count");
	},

	audience_scope(frm) {
		frm.trigger("show_count");
	},

	show_count(frm) {
		const rows = (frm.doc.audience || []).map(({ audience_type, audience, include_sub }) => ({ audience_type, audience, include_sub }));
		const field = frm.fields_dict.audience_scope;
		const scope = frm.doc.audience_scope;
		const ticket = (frm.bb_ticket = (frm.bb_ticket || 0) + 1);
		const show = (text) => field.set_description(text);
		if (!scope || (scope === "Chosen" && !rows.length)) return show(__("Needed to publish. A person who joins a department or a role later can read it too"));
		frappe.call({ method: BB_BOARD + "count_audience", args: { scope, rows: JSON.stringify(rows) } }).then((r) => {
			if (ticket === frm.bb_ticket) show(__("{0} people besides you can read it now", [r.message]));
		});
	},

	pick_audience(frm) {
		frappe.call(BB_BOARD + "get_audience_choices").then((r) => {
			const c = r.message;
			const names = {};
			const some = (list) => (txt) => Promise.resolve(list.filter((x) => !txt || x.description.toLowerCase().includes(txt.toLowerCase())));
			const choice = (type, value, label, depth) => {
				names[type + value] = label;
				return { value, description: "　".repeat(depth || 0) + label };
			};
			const lists = {
				companies: c.companies.map((x) => choice("Company", x, x)),
				departments: c.departments.map((x) => choice("Department", x.value, x.label, x.depth)),
				roles: c.roles.map((x) => choice("Role", x.value, x.label)),
			};
			const d = new frappe.ui.Dialog({
				title: __("Add to the Audience"),
				fields: [
					{ fieldname: "departments", fieldtype: "MultiSelectList", label: __("Departments"), get_data: some(lists.departments) },
					{ fieldname: "include_sub", fieldtype: "Check", label: __("Include Sub-departments"), default: 1 },
					{
						fieldname: "people",
						fieldtype: "MultiSelectPills",
						label: __("People"),
						placeholder: __("Type a name or a department"),
						get_data: (txt) => {
							if (!txt) return [];
							return frappe.call("japan_workplace.schedule.api.search_people", { txt }).then((q) =>
								(q.message || []).map((p) => {
									names["User" + p.value] = p.label;
									return { value: p.value, label: bb_esc(p.label), description: bb_esc(p.description) };
								})
							);
						},
					},
					{ fieldname: "companies", fieldtype: "MultiSelectList", label: __("Companies"), get_data: some(lists.companies) },
					{ fieldname: "roles", fieldtype: "MultiSelectList", label: __("Roles"), get_data: some(lists.roles) },
				],
				primary_action_label: __("Add"),
				primary_action(v) {
					d.hide();
					const have = new Set((frm.doc.audience || []).map((a) => a.audience_type + a.audience));
					const add = (type, values) =>
						(values || []).forEach((audience) => {
							if (have.has(type + audience)) return;
							const row = frm.add_child("audience");
							Object.assign(row, { audience_type: type, audience, label: names[type + audience] || audience, include_sub: type === "Department" ? (v.include_sub ? 1 : 0) : 0 });
						});
					add("Department", v.departments);
					add("User", v.people);
					add("Company", v.companies);
					add("Role", v.roles);
					frm.refresh_field("audience");
					frm.dirty();
					frm.trigger("show_count");
				},
			});
			d.fields_dict.people.get_label = (u) => bb_esc(names["User" + u] || u);
			d.show();
		});
	},

	preview(frm) {
		const doc = frm.doc;
		const d = new frappe.ui.Dialog({ title: __("Preview"), size: "large" });
		const meta = [bb_esc(doc.category), bb_esc(doc.sender_name || frappe.session.user_fullname)].filter(Boolean).join(" / ");
		$(d.body).html(
			`<h3>${bb_esc(doc.title || "")}</h3><div class="text-muted small" style="margin-bottom:var(--margin-md)">${meta}</div>
			<div class="ql-editor read-mode">${frappe.dom.remove_script_and_style(doc.content || "")}</div>`
		);
		d.show();
	},

	make_circulation(frm) {
		const go = () => frappe.new_doc("Circulation", { title: frm.doc.title, content: frm.doc.content });
		if (/\/private\/files\//.test(frm.doc.content || "")) {
			frappe.confirm(__("The pictures in the text belong to this post. People who cannot read the post will not see them in the circulation. Go on?"), go);
		} else go();
	},
});

frappe.ui.form.on("Bulletin Audience", {
	audience_remove: (frm) => frm.trigger("show_count"),
	include_sub: (frm) => frm.trigger("show_count"),
});
