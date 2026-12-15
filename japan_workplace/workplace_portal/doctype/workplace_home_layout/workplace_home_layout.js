// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

frappe.ui.form.on("Workplace Home Layout", {
	setup(frm) {
		frm.set_query("document_type", "links", () => ({ filters: { istable: 0, issingle: 0 } }));
	},
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Workplace Home"), () => frappe.set_route("workplace-home"));
		frm.add_custom_button(__("Preview for a Person"), () => preview());
	},
});

frappe.ui.form.on("Workplace Home Part", {
	set_list(frm, cdt, cdn) {
		const row = frappe.get_doc(cdt, cdn);
		frappe.require("/assets/japan_workplace/js/workplace_home_editor.js", () =>
			frappe
				.call("japan_workplace.workplace_portal.personal.get_doctypes")
				.then((r) => japan_workplace.home.edit_list(row, r.message))
				.then((found) => found && frappe.model.set_value(cdt, cdn, found))
		);
	},
});

function preview() {
	const esc = frappe.utils.escape_html;
	const d = new frappe.ui.Dialog({
		title: __("Preview for a Person"),
		fields: [
			{
				fieldname: "user",
				fieldtype: "Link",
				options: "User",
				label: __("Person", null, "Workplace Home"),
				description: __("Which layout and parts this person gets. The contents are not shown."),
				get_query: () => ({ filters: { enabled: 1, user_type: "System User" } }),
				change: () => show(),
			},
			{ fieldname: "result", fieldtype: "HTML" },
		],
	});
	const show = () => {
		const user = d.get_value("user");
		const $result = d.fields_dict.result.$wrapper.empty();
		if (!user) return;
		frappe.call("japan_workplace.workplace_portal.home.get_layout", { user }).then((r) => {
			if (!r.message || d.get_value("user") !== user) return;
			const part = (p) =>
				`<div style="border:1px solid var(--border-color);border-radius:var(--border-radius);padding:6px 8px;margin-bottom:8px"><b>${esc(p.title)}</b>${(p.items || [])
					.map((i) => `<div class="small text-muted">${esc(i.label)}</div>`)
					.join("")}</div>`;
			const column = (name) => `<div>${r.message.parts.filter((p) => p.column === name).map(part).join("")}</div>`;
			$result.html(`<p>${r.message.own ? __("This person arranged the page for themselves") : r.message.layout ? __("This person gets the layout {0}", [esc(r.message.layout)]) : __("This person gets the standard layout")}</p>
				<div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px">${["Left", "Center", "Right"].map(column).join("")}</div>`);
		});
	};
	d.show();
}
