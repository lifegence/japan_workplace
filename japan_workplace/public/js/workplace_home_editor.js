// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

// Changing the personal page: adding, moving, setting and removing its parts. Loaded only when someone starts to
// change a page. `edit_list` is also used by the form Workplace Home Layout, where administrators make the same lists.

frappe.provide("japan_workplace.home");

(() => {
	const COLUMNS = ["Left", "Center", "Right"];
	const esc = (s) => frappe.utils.escape_html(String(s === null || s === undefined ? "" : s));
	const part_label = (part) => __(part, null, "Workplace Home Part");

	// What a list shows: the kind of document, the conditions and the order. Resolves with the changed values, or null.
	japan_workplace.home.edit_list = (values, doctypes) =>
		new Promise((resolve) => {
			let group = null;
			let shown = null;
			let done = false;
			const d = new frappe.ui.Dialog({
				title: __("Choose What to List"),
				fields: [
					{
						fieldname: "document_type",
						fieldtype: "Autocomplete",
						options: doctypes,
						label: __("Document Type", null, "Workplace Home"),
						reqd: 1,
						onchange: () => show_fields(d.get_value("document_type")),
					},
					{ fieldname: "title", fieldtype: "Data", label: __("Heading"), description: __("Empty: the name of the documents") },
					{ fieldname: "only_mine", fieldtype: "Select", label: __("Whose"), options: [{ value: "", label: __("Everyone's") }] },
					{ fieldtype: "Section Break", label: __("Conditions") },
					{ fieldname: "filters", fieldtype: "HTML" },
					{ fieldtype: "Section Break" },
					{ fieldname: "sort_by", fieldtype: "Select", label: __("Sort By"), options: [{ value: "modified", label: __("Last Updated On") }] },
					{ fieldtype: "Column Break" },
					{
						fieldname: "order",
						fieldtype: "Select",
						label: __("Order", null, "Workplace Home"),
						options: [
							{ value: "desc", label: __("Largest or latest first") },
							{ value: "asc", label: __("Smallest or earliest first") },
						],
					},
					{ fieldtype: "Column Break" },
					{ fieldname: "rows", fieldtype: "Int", label: __("Rows"), description: __("At most 20") },
				],
				primary_action_label: __("OK"),
				primary_action: (v) => {
					if (shown !== v.document_type || !group) return;
					done = true;
					d.hide();
					resolve({
						document_type: v.document_type,
						title: v.title || "",
						only_mine: v.only_mine || "",
						list_filters: JSON.stringify(group.get_filters().map((f) => f.slice(0, 4))),
						sort_by: v.sort_by || "modified",
						sort_descending: v.order === "asc" ? 0 : 1,
						rows: v.rows || 5,
					});
				},
			});
			d.onhide = () => done || resolve(null);

			const show_fields = (doctype) => {
				if (!doctype || doctype === shown || !doctypes.some((o) => o.value === doctype)) return;
				const first = doctype === values.document_type;
				shown = doctype;
				group = null;
				const $area = d.fields_dict.filters.$wrapper.empty();
				frappe.model.with_doctype(doctype, () => {
					if (shown !== doctype) return;
					const label = (f) => __(f.label, null, doctype);
					const fields = frappe.get_meta(doctype).fields;
					d.set_df_property("only_mine", "options", [
						{ value: "", label: __("Everyone's") },
						...fields.filter((f) => f.fieldtype === "Link" && f.options === "User").map((f) => ({ value: f.fieldname, label: __("Mine: {0} is me", [label(f)]) })),
						{ value: "_assign", label: __("Mine: assigned to me") },
						{ value: "owner", label: __("Mine: made by me") },
					]);
					d.set_df_property("sort_by", "options", [
						{ value: "modified", label: __("Last Updated On") },
						{ value: "creation", label: __("Created On") },
						...fields.filter((f) => ["Date", "Datetime", "Int", "Float", "Currency", "Percent"].includes(f.fieldtype) && !f.hidden).map((f) => ({ value: f.fieldname, label: label(f) })),
					]);
					d.set_value("only_mine", (first && values.only_mine) || "");
					d.set_value("sort_by", (first && values.sort_by) || "modified");
					d.set_value("order", first && values.sort_by && !values.sort_descending ? "asc" : "desc");
					group = new frappe.ui.FilterGroup({ parent: $area, doctype, on_change: () => {} });
					let filters = [];
					try {
						filters = first ? JSON.parse(values.list_filters || "[]") : [];
					} catch (e) {
						filters = []; // written by hand in the form and not readable
					}
					group.add_filters_to_filter_group(filters);
				});
			};
			d.show();
			d.set_values({ document_type: values.document_type, title: values.title, rows: values.rows || 5 });
			show_fields(values.document_type);
		});

	japan_workplace.home.Editor = class {
		// opts: $body, page, on_close(saved)
		constructor(opts) {
			Object.assign(this, opts);
			this.api = "japan_workplace.workplace_portal.personal.";
		}

		start() {
			return frappe.call(this.api + "get_editor").then((r) => {
				Object.assign(this, r.message);
				this.parts.forEach((p) => (p.column = COLUMNS.includes(p.column) ? p.column : "Left"));
				this.$body.off(".wh_edit");
				this.$body.on("click.wh_edit", "[data-do]", (ev) => {
					const $b = $(ev.currentTarget);
					this[$b.attr("data-do")](Number($b.attr("data-i")), $b.attr("data-column"));
				});
				this.draw();
			});
		}

		label(p) {
			if (p.title) return p.title;
			if (p.part === "List") return __(p.document_type);
			if (p.part === "Today's Schedule" && p.period) return __("Schedule: {0}", [__(p.period)]);
			return part_label(p.part);
		}

		about(p) {
			const links = (where) => this.links.filter((l) => l.shown_in === where).map((l) => l.label).join("、");
			if (p.part === "Links" || p.part === "Quick Actions") return links(p.part) || __("No links yet. Add them with Settings.");
			if (p.part === "Figures") return this.cards.map((c) => (this.choices.cards.find((x) => x.name === c) || {}).label || c).join("、") || __("No figures yet. Choose them with Settings.");
			if (p.part === "List") return `${part_label("List")}：${__(p.document_type)}`;
			return "";
		}

		draw(focus) {
			const button = (what, i, icon, label, off) =>
				`<button type="button" class="btn btn-default btn-xs" data-do="${what}" data-i="${i}" title="${label}" aria-label="${label}" ${off ? "disabled" : ""}>${icon}</button>`;
			const card = (p) => {
				const i = this.parts.indexOf(p);
				return `<section class="wh-part wh-edit-part" data-i="${i}"><div class="wh-edit-name"><b>${esc(this.label(p))}</b>
					<div class="text-muted small">${esc(this.about(p))}</div></div>
					<div class="wh-edit-buttons">${button("up", i, frappe.utils.icon("chevron-up", "sm"), __("Move Up"), this.at_end(i, -1))}${button("down", i, frappe.utils.icon("chevron-down", "sm"), __("Move Down"), this.at_end(i, 1))}${button("set", i, __("Settings"), __("Settings"))}${button("remove", i, frappe.utils.icon("x", "sm"), __("Remove"))}</div></section>`;
			};
			this.$body.html(
				`<div class="wh-edit-note">${__("Arrange your own page. Drag the parts or use the arrows, then press Save. Only you see this page.")}</div>
				<div class="wh-columns wh-editing">${COLUMNS.map(
					(c) => `<div class="wh-edit-column"><div class="wh-column wh-drop" data-column="${c}">${this.parts.filter((p) => p.column === c).map(card).join("")}</div>
						<button type="button" class="btn btn-default btn-sm wh-add" data-do="add" data-column="${c}">${frappe.utils.icon("plus", "sm")} ${__("Add a Part")}</button></div>`
				).join("")}</div>`
			);
			this.$body.find(".wh-drop").each((_n, el) => {
				new Sortable(el, { group: "workplace-home", animation: 150, delay: 250, delayOnTouchOnly: true, filter: "button", preventOnFilter: false, onEnd: () => this.read_order() });
			});
			if (focus) this.$body.find(`[data-do="${focus[0]}"][data-i="${this.parts.indexOf(focus[1])}"]`).trigger("focus");
		}

		read_order() {
			const sorted = [];
			this.$body.find(".wh-drop").each((_n, el) => {
				$(el).children("[data-i]").each((_m, card) => {
					const p = this.parts[Number($(card).attr("data-i"))];
					p.column = $(el).attr("data-column");
					sorted.push(p);
				});
			});
			this.parts = sorted;
			this.draw();
		}

		at_end(i, step) {
			const p = this.parts[i];
			const same = this.parts.filter((x) => x.column === p.column);
			return p.column === COLUMNS[step < 0 ? 0 : 2] && same.indexOf(p) === (step < 0 ? 0 : same.length - 1);
		}

		// Past the end of a column comes the next column, so the arrows reach every place.
		move(i, step) {
			const p = this.parts[i];
			const by_column = COLUMNS.map((c) => this.parts.filter((x) => x.column === c));
			const c = COLUMNS.indexOf(p.column);
			const at = by_column[c].indexOf(p);
			by_column[c].splice(at, 1);
			if (at + step >= 0 && at + step <= by_column[c].length) by_column[c].splice(at + step, 0, p);
			else if (by_column[c + step]) {
				by_column[c + step].splice(step < 0 ? by_column[c + step].length : 0, 0, p);
				p.column = COLUMNS[c + step];
			} else by_column[c].splice(at, 0, p);
			this.parts = by_column.flat();
			this.draw([step < 0 ? "up" : "down", p]);
		}

		up(i) {
			this.move(i, -1);
		}

		down(i) {
			this.move(i, 1);
		}

		remove(i) {
			this.parts.splice(i, 1);
			this.draw();
		}

		add(_i, column) {
			const there = new Set(this.parts.map((p) => p.part));
			const left = this.choices.parts.filter((p) => p === "List" || !there.has(p));
			const d = new frappe.ui.Dialog({
				title: __("Add a Part"),
				fields: [
					{
						fieldname: "part",
						fieldtype: "Select",
						label: __("Part"),
						reqd: 1,
						options: left.map((p) => ({ value: p, label: p === "List" ? __("List of documents you choose") : part_label(p) })),
						default: left[0],
					},
				],
				primary_action_label: __("Add"),
				primary_action: (v) => {
					d.hide();
					const p = { part: v.part, column, rows: 5, period: "" };
					if (v.part !== "List") {
						this.parts.push(p);
						this.draw(["set", p]);
						if (["Links", "Figures"].includes(v.part)) this.set(this.parts.indexOf(p));
						return;
					}
					japan_workplace.home.edit_list(p, this.choices.doctypes).then((found) => {
						if (!found) return;
						this.parts.push(Object.assign(p, found));
						this.draw(["set", p]);
					});
				},
			});
			d.show();
		}

		set(i) {
			const p = this.parts[i];
			const redraw = () => this.draw(["set", p]);
			if (p.part === "List") {
				return japan_workplace.home.edit_list(p, this.choices.doctypes).then((found) => {
					if (found) Object.assign(p, found);
					redraw();
				});
			}
			const fields = [{ fieldname: "title", fieldtype: "Data", label: __("Heading"), default: p.title, description: __("Empty: the name of the part") }];
			if (p.part === "Today's Schedule") {
				fields.push({
					fieldname: "period",
					fieldtype: "Select",
					label: __("Period"),
					options: ["", "This Week", "Next 7 Days"].map((v) => ({ value: v, label: __(v || "Today") })),
					default: p.period || "",
				});
			} else if (p.part === "Links" || p.part === "Quick Actions") {
				fields.push({
					fieldname: "links",
					fieldtype: "Table",
					label: __("Links"),
					description: __("Enter either a URL or a document type in each row"),
					data: this.links.filter((l) => l.shown_in === p.part).map((l) => ({ ...l })),
					fields: [
						{ fieldname: "label", fieldtype: "Data", label: __("Label"), in_list_view: 1, reqd: 1, columns: 3 },
						{ fieldname: "url", fieldtype: "Data", label: __("URL"), in_list_view: 1, columns: 3 },
						{ fieldname: "document_type", fieldtype: "Autocomplete", options: this.choices.doctypes, label: __("Document Type", null, "Workplace Home"), in_list_view: 1, columns: 2 },
						{ fieldname: "new_document", fieldtype: "Check", label: __("New"), in_list_view: 1, columns: 1 },
					],
				});
			} else if (p.part === "Figures") {
				fields.push({
					fieldname: "cards",
					fieldtype: "MultiCheck",
					label: __("Figures"),
					columns: 1,
					options: this.choices.cards.map((c) => ({ value: c.name, label: c.label, checked: this.cards.includes(c.name) })),
				});
				if (!this.choices.cards.length) fields.push({ fieldname: "none", fieldtype: "HTML", options: `<p class="text-muted">${__("There are no number cards you can use.")}</p>` });
			} else {
				fields.push({ fieldname: "rows", fieldtype: "Int", label: __("Rows"), default: p.rows || 5, description: __("At most 20") });
			}
			const d = new frappe.ui.Dialog({
				title: part_label(p.part),
				size: p.part === "Links" || p.part === "Quick Actions" ? "large" : undefined,
				fields,
				primary_action_label: __("OK"),
				primary_action: (v) => {
					if (v.links || d.fields_dict.links) {
						const rows = (v.links || []).filter((l) => l.label || l.url || l.document_type);
						const bad = rows.findIndex((l) => !l.label || Boolean(l.url) === Boolean(l.document_type));
						if (bad >= 0) return frappe.msgprint(__("Row {0}: enter a label and either a URL or a document type", [bad + 1]));
						this.links = this.links.filter((l) => l.shown_in !== p.part).concat(
							rows.map((l) => ({ label: l.label, url: l.url, document_type: l.document_type, new_document: l.new_document ? 1 : 0, icon: l.icon, shown_in: p.part }))
						);
					}
					if (d.fields_dict.cards) this.cards = d.fields_dict.cards.get_checked_options();
					Object.assign(p, { title: v.title || "" }, d.fields_dict.period ? { period: v.period || "" } : {}, v.rows ? { rows: v.rows } : {});
					d.hide();
					redraw();
				},
			});
			d.show();
		}

		save() {
			if (!this.parts.length) return frappe.msgprint(__("Place at least one part"));
			return frappe
				.call({ method: this.api + "save", type: "POST", args: { parts: this.parts, links: this.links, cards: this.cards }, freeze: true })
				.then(() => {
					frappe.show_alert({ message: __("Your page was saved"), indicator: "green" });
					this.close();
				});
		}

		reset() {
			frappe.confirm(__("Go back to the standard page? What you arranged is deleted."), () =>
				frappe.call({ method: this.api + "reset", type: "POST", freeze: true }).then(() => this.close())
			);
		}

		close() {
			this.$body.off(".wh_edit");
			this.on_close();
		}
	};
})();
