// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

// Departments, the people, and the person who is open. /desk/employee-directory/<id> opens one. On a narrow screen the
// list and the person take turns. The server sends only what colleagues may see.

frappe.pages["employee-directory"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Employee Directory"), single_column: true });
	wrapper.directory = new EmployeeDirectory(page);
};

frappe.pages["employee-directory"].on_page_show = (wrapper) => {
	wrapper.directory && wrapper.directory.on_show();
};

class EmployeeDirectory {
	constructor(page) {
		this.page = page;
		this.api = "japan_workplace.workplace_portal.directory.";
		this.esc = (s) => frappe.utils.escape_html(String(s === null || s === undefined ? "" : s));
		this.department = "";
		this.people = [];
		this.add_style();
		this.$body = $(`<div class="employee-directory">
			<nav class="ed-side" aria-label="${this.esc(__("Department"))}"></nav><div class="ed-list"></div><div class="ed-person"></div></div>`).appendTo(page.main);
		this.$side = this.$body.find(".ed-side");
		this.$list = this.$body.find(".ed-list");
		this.$person = this.$body.find(".ed-person");
		const reload = () => this.load();
		this.search = page.add_field({ fieldname: "search", label: __("Name, department, extension or e-mail"), fieldtype: "Data", change: frappe.utils.debounce(reload, 300) });
		this.bind();
	}

	on_show() {
		const name = frappe.get_route()[1] || null;
		if (!this.people.length || name === this.open_id) this.load();
		name ? this.open(name) : this.close();
	}

	load(more) {
		const ticket = (this.ticket = (this.ticket || 0) + 1);
		const args = { txt: this.search.get_value() || "", department: this.department, start: more ? this.people.length : 0 };
		return frappe.call(this.api + "get_people", args).then((r) => {
			if (ticket !== this.ticket || !r.message) return;
			const d = r.message;
			this.people = more ? this.people.concat(d.people) : d.people;
			this.total = d.total;
			this.departments = d.departments;
			this.not_employee = d.not_employee;
			this.render_side();
			this.render_list();
		});
	}

	render_side() {
		const item = (value, label, depth) =>
			`<button type="button" class="ed-dept ${value === this.department ? "ed-on" : ""}" data-department="${encodeURIComponent(value)}" style="--depth:${depth}" ${value === this.department ? 'aria-current="true"' : ""}>${this.esc(label)}</button>`;
		this.$side.html(item("", __("Everyone"), 0) + this.departments.map((d) => item(d.value, d.label, d.depth)).join(""));
	}

	avatar(p, size) {
		return p.image
			? `<img class="ed-photo ed-${size}" src="${this.esc(p.image)}" alt="" loading="lazy">`
			: `<span class="ed-photo ed-initial ed-${size}" aria-hidden="true">${this.esc([...(p.full_name || "?")][0])}</span>`;
	}

	posts(p) {
		return [p.department, ...p.concurrent.map((d) => __("{0} (concurrent)", [d]))].filter(Boolean).join("、");
	}

	render_list() {
		if (!this.people.length) {
			const text = this.not_employee
				? __("You are not registered as an employee, so no one can be shown.")
				: this.search.get_value() || this.department
				? __("No one matches.")
				: __("There is no one in the directory.");
			this.$list.html(`<div class="ed-empty text-muted">${text}</div>`);
			return;
		}
		const rows = this.people.map(
			(p) => `<button type="button" class="ed-row ${p.id === this.open_id ? "ed-on" : ""}" data-person="${encodeURIComponent(p.id)}">${this.avatar(p, "small")}
				<span class="ed-main"><span class="ed-name">${this.esc(p.full_name)}${p.kana ? ` <span class="text-muted small">${this.esc(p.kana)}</span>` : ""}</span>
				<span class="text-muted small">${this.esc([this.posts(p), p.designation].filter(Boolean).join("　"))}</span></span>
				${p.now ? `<span class="ed-now small">${this.esc(p.now)}</span>` : ""}
				${p.extension ? `<span class="ed-ext small"><span class="text-muted">${__("Ext.")}</span> ${this.esc(p.extension)}</span>` : ""}</button>`
		);
		this.$list.html(
			`<div class="ed-total text-muted small" aria-live="polite">${__("{0} people", [this.total])}</div>${rows.join("")}${
				this.total > this.people.length ? `<button type="button" class="btn btn-sm btn-default ed-more">${__("Show More")}</button>` : ""
			}`
		);
	}

	// One person ---------------------------------------------------------------

	close() {
		this.open_id = null;
		this.reading(false);
		this.$list.find(".ed-on").removeClass("ed-on");
		this.$person.html(`<div class="ed-empty text-muted">${__("Choose a person to see how to reach them.")}</div>`);
	}

	reading(on) {
		this.$body.toggleClass("ed-reading", on);
		$(this.page.wrapper).toggleClass("ed-reading-page", on);
	}

	open(id) {
		this.open_id = id;
		this.reading(true);
		this.$list.find(".ed-row").each((_i, el) => $(el).toggleClass("ed-on", decodeURIComponent($(el).attr("data-person")) === id));
		const gone = () => this.open_id === id && this.$person.html(`${this.back()}<div class="ed-empty text-muted">${__("This person is not in the directory")}</div>`);
		return frappe.call({ method: this.api + "get_person", args: { name: id } }).then((r) => {
			if (this.open_id !== id) return;
			r.message ? this.render_person(r.message) : gone();
		}, gone);
	}

	back() {
		return `<div class="ed-back-bar"><button type="button" class="btn btn-sm btn-default ed-back">${__("Back to the list")}</button></div>`;
	}

	render_person(p) {
		this.person = p;
		const esc = this.esc;
		const phone = (n) => `<a href="tel:${esc(String(n).replace(/[^\d+#*]/g, ""))}">${esc(n)}</a>`;
		const row = (label, html) => (html ? `<dt>${label}</dt><dd>${html}</dd>` : "");
		const button = (cls, label) => `<button type="button" class="btn btn-sm btn-default ${cls}">${label}</button>`;
		const tools = [
			p.user ? button("ed-schedule", __("See Schedule")) : "",
			p.user && !p.me ? button("ed-meet", __("Arrange a Meeting")) : "",
			p.chat ? button("ed-chat", __("Chat")) : "",
			p.user && !p.me ? button("ed-phone", __("Take a Phone Message")) : "",
			p.me ? button("ed-where", __("My Whereabouts")) : "",
			p.email ? `<a class="btn btn-sm btn-default" href="mailto:${encodeURIComponent(p.email)}">${__("E-mail")}</a>` : "",
		].join("");
		this.$person.html(`${this.back()}
			<div class="ed-top">${this.avatar(p, "large")}<div><h3>${esc(p.full_name)}</h3>${p.kana ? `<div class="text-muted">${esc(p.kana)}</div>` : ""}
				${p.now ? `<span class="ed-mark">${__("Now", null, "Workplace Home")}：${esc(p.now)}</span>` : ""}
				${p.today.filter((t) => t !== p.now).map((t) => `<span class="ed-mark">${__("Today")}：${esc(t)}</span>`).join("")}</div></div>
			${tools ? `<div class="ed-tools">${tools}</div>` : ""}
			<dl class="ed-facts">
				${row(__("Department"), esc(this.posts(p)))}${row(__("Designation"), esc(p.designation))}
				${row(__("Extension Number"), esc(p.extension))}${row(__("Work Mobile"), p.work_mobile ? phone(p.work_mobile) : "")}
				${row(__("Company Email"), p.email ? `<a href="mailto:${encodeURIComponent(p.email)}">${esc(p.email)}</a>` : "")}
				${row(__("Superior"), p.superior ? `<a href="/desk/employee-directory/${encodeURIComponent(p.superior.id)}">${esc(p.superior.full_name)}</a>` : "")}
				${row(__("Branch"), esc(p.branch))}${row(__("Company"), esc(p.company))}
			</dl>`);
	}

	chat(user) {
		// Opened before the call, or the browser takes it for a pop-up.
		const tab = window.open("", "_blank");
		frappe.call({ method: "raven.api.raven_channel.create_direct_message_channel", args: { user_id: user } }).then(
			(r) => {
				const url = r.message && `/raven/dm-channel/${encodeURIComponent(r.message)}`;
				if (!url) return tab && tab.close();
				tab ? (tab.location.href = url) : (window.location.href = url);
			},
			() => tab && tab.close()
		);
	}

	bind() {
		const value = (ev, attr) => decodeURIComponent($(ev.currentTarget).attr(attr));
		const schedule = (options) => {
			frappe.provide("japan_workplace");
			japan_workplace.show_schedule = options;
			frappe.set_route("group-schedule");
		};
		this.$body
			.on("click", "[data-department]", (ev) => {
				this.department = value(ev, "data-department");
				this.load();
			})
			.on("click", "[data-person]", (ev) => {
				const id = value(ev, "data-person");
				id === this.open_id ? this.open(id) : frappe.set_route("employee-directory", id);
			})
			.on("click", ".ed-more", () => this.load(true))
			.on("click", ".ed-back", () => frappe.set_route("employee-directory"))
			.on("click", ".ed-schedule", () => schedule({ users: [this.person.user], names: { [this.person.user]: this.person.full_name } }))
			.on("click", ".ed-meet", () => schedule({ users: [this.person.user], names: { [this.person.user]: this.person.full_name }, find: 1 }))
			.on("click", ".ed-chat", () => this.chat(this.person.user))
			.on("click", ".ed-phone", () => frappe.new_doc("Phone Message", { for_user: this.person.user }))
			.on("click", ".ed-where", () => japan_workplace.whereabouts_dialog(() => this.open(this.open_id)));
	}

	add_style() {
		if (document.getElementById("employee-directory-style")) return;
		$(`<style id="employee-directory-style">
			.employee-directory { display: grid; grid-template-columns: 220px minmax(280px, 1fr) minmax(280px, 1fr); min-height: 60vh; }
			.ed-side, .ed-list { padding: var(--padding-sm); border-right: 1px solid var(--border-color); min-width: 0; }
			.ed-dept, .ed-row { display: block; width: 100%; border: 0; background: none; color: var(--text-color); text-align: left; border-radius: var(--border-radius); }
			.ed-dept { padding: 6px 8px 6px calc(8px + var(--depth) * 14px); font-size: var(--text-sm); overflow-wrap: anywhere; }
			.ed-dept:hover, .ed-row:hover, .ed-dept.ed-on, .ed-row.ed-on { background: var(--subtle-fg); }
			.ed-dept:focus-visible, .ed-row:focus-visible { outline: 2px solid var(--primary); outline-offset: -2px; }
			.ed-total { padding: 4px 8px; }
			.ed-row { display: flex; align-items: center; gap: 10px; padding: 8px; border-bottom: 1px solid var(--border-color); border-radius: 0; }
			.ed-main { flex: 1; min-width: 0; }
			.ed-main > span { display: block; overflow-wrap: anywhere; }
			.ed-ext { flex: none; }
			.ed-now { flex: none; color: var(--text-muted); margin-right: 8px; }
			.ed-photo { flex: none; border-radius: 50%; object-fit: cover; }
			.ed-small { width: 32px; height: 32px; }
			.ed-large { width: 64px; height: 64px; font-size: 24px; }
			.ed-initial { display: inline-flex; align-items: center; justify-content: center; background: var(--subtle-fg); border: 1px solid var(--border-color); color: var(--text-color); }
			.ed-more { margin: var(--margin-sm) 0; }
			.ed-empty { padding: var(--padding-lg) var(--padding-sm); }
			.ed-person { padding: var(--padding-md) var(--padding-lg); min-width: 0; }
			.ed-top { display: flex; align-items: center; gap: var(--margin-md); }
			.ed-top h3 { margin: 0; overflow-wrap: anywhere; }
			.ed-mark { display: inline-block; font-size: var(--text-xs); border: 1px solid var(--border-color); border-radius: 4px; padding: 0 6px; margin: 4px 4px 0 0; }
			.ed-tools { display: flex; flex-wrap: wrap; gap: 8px; margin-top: var(--margin-md); }
			.ed-facts { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 8px 16px; margin: var(--margin-md) 0; }
			.ed-facts dt { color: var(--text-muted); font-weight: normal; }
			.ed-facts dd { margin: 0; overflow-wrap: anywhere; }
			.ed-back-bar { display: none; margin-bottom: var(--margin-sm); }
			@media (max-width: 991px) {
				.employee-directory { display: block; }
				.ed-side { display: flex; overflow-x: auto; gap: 4px; border-right: 0; }
				.ed-dept { width: auto; flex: none; padding-left: 8px; white-space: nowrap; }
				.ed-list { border-right: 0; }
				.ed-back-bar { display: block; }
				.ed-person { display: none; padding: var(--padding-md); }
				.ed-reading .ed-side, .ed-reading .ed-list { display: none; }
				.ed-reading .ed-person { display: block; }
				.ed-reading-page .page-form { display: none !important; }
			}
		</style>`).appendTo("head");
	}
}
