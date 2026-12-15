// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

// Today, what waits for me and the news on one screen. Each part is read by itself: a slow or broken one does not hold
// back the others.

frappe.pages["workplace-home"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Workplace Home"), single_column: true });
	wrapper.home = new WorkplaceHome(page);
};

frappe.pages["workplace-home"].on_page_show = (wrapper) => {
	wrapper.home && wrapper.home.show();
};

const EDITOR = "/assets/japan_workplace/js/workplace_home_editor.js";
// Documents whose changes redraw a part. Changes that do not announce themselves are read every few minutes.
const WATCHED = {
	"Today's Schedule": ["Event", "Facility Booking", "Leave Application", "Attendance Request"],
	"Waiting for Me": ["Ringi", "Circulation", "Bulletin Post", "Facility Booking"],
	"My Requests": ["Ringi", "Bulletin Post", "Facility Booking"],
	Announcements: ["Bulletin Post"],
	"Department Today": ["Leave Application", "Attendance Request", "Whereabouts"],
	"Phone Messages": ["Phone Message"],
	"My ToDo": ["ToDo"],
};
const SETTLE = 1000; // ms to wait for more changes
const AT_MOST_EVERY = 5000; // ms between two readings of a part, however busy the site is
const EVERY = 5 * 60 * 1000;

class WorkplaceHome {
	constructor(page) {
		this.page = page;
		this.api = "japan_workplace.workplace_portal.home.";
		this.esc = (s) => frappe.utils.escape_html(String(s === null || s === undefined ? "" : s));
		this.add_style();
		this.$body = $('<div class="workplace-home"></div>').appendTo(page.main);
		this.set_buttons();
		this.$body.on("click", "[data-new]", (ev) => frappe.new_doc(decodeURIComponent($(ev.currentTarget).attr("data-new"))));
		this.$body.on("click", "[data-task]", (ev) => {
			const [doctype, name] = JSON.parse(decodeURIComponent($(ev.currentTarget).attr("data-task")));
			this.handle(doctype, name);
		});
		this.watch();
	}

	set_buttons() {
		const page = this.page;
		page.clear_actions();
		page.clear_menu();
		page.clear_inner_toolbar();
		if (this.editor) {
			page.set_primary_action(__("Save"), () => this.editor.save());
			page.set_secondary_action(__("Cancel"), () => this.editor.close());
			if (this.editor.own) page.add_inner_button(__("Back to the Standard Page"), () => this.editor.reset());
			return;
		}
		page.set_secondary_action(__("Refresh"), () => this.load(), "refresh");
		page.add_inner_button(__("My Whereabouts"), () => japan_workplace.whereabouts_dialog());
		if (this.layout && this.layout.can_change) page.add_inner_button(__("Customize This Page"), () => this.edit());
		if (frappe.user.has_role("System Manager")) {
			page.add_menu_item(__("Home Page Layouts"), () => frappe.set_route("List", "Workplace Home Layout"));
		}
		this.add_line_button();
	}

	add_line_button() {
		const api = "japan_workplace.line_connect.webhook.";
		const add = (s) => {
			if (!s.enabled || this.editor) return;
			const label = s.status === "Linked" ? __("LINE (Connected)") : __("Connect LINE");
			this.page.add_inner_button(label, () => this.line_dialog(s));
		};
		if (this.line_status) return add(this.line_status);
		frappe.xcall(api + "my_status").then((s) => {
			this.line_status = s;
			add(s);
		});
	}

	line_dialog(status) {
		const api = "japan_workplace.line_connect.webhook.";
		const d = new frappe.ui.Dialog({ title: __("Connect LINE") });
		const show = (r) => {
			const linked = status.status === "Linked";
			d.$body.html(`
				<p>${linked ? __("Your LINE is connected. To connect another LINE account, send this code from it.") :
					__("Add the company's LINE Official Account as a friend, then send this code in the chat.")}</p>
				<div style="font-size: 2rem; letter-spacing: 0.3em; text-align: center; margin: 12px 0;">${this.esc(r.code)}</div>
				<p class="text-muted small">${__("Valid until {0}", [frappe.datetime.str_to_user(r.expires)])}</p>
				<p class="text-muted small">${__("In LINE: send 出勤 or 退勤 to clock in or out, or a photo of a receipt for an expense claim.")}</p>`);
		};
		frappe.xcall(api + "issue_code").then((r) => {
			show(r);
			if (status.status === "Linked") {
				d.set_secondary_action_label(__("Disconnect"));
				d.set_secondary_action(() => frappe.xcall(api + "unlink").then(() => {
					this.line_status = null;
					d.hide();
					this.set_buttons();
				}));
			}
			d.show();
		});
	}

	edit() {
		if (this.editor || this.opening) return;
		this.opening = true;
		return new Promise((done) => frappe.require(EDITOR, done))
			.then(() => {
				const editor = new japan_workplace.home.Editor({
					$body: this.$body,
					on_close: () => {
						this.editor = null;
						this.drawn = null;
						this.load();
					},
				});
				this.ticket = (this.ticket || 0) + 1; // what is still being read is not drawn over the editor
				return editor.start().then(() => {
					this.editor = editor;
					this.set_buttons();
				});
			})
			.finally(() => (this.opening = false));
	}

	// Keeping up to date ---------------------------------------------------------

	show() {
		this.visible = true;
		this.listen();
		if (!this.editor) this.load();
	}

	watch() {
		this.changed = new Set();
		this.on_change = (data) => {
			if (!data || !this.layout || this.editor) return;
			this.layout.parts.forEach((p, i) => this.watched(p).includes(data.doctype) && this.changed.add(i));
			if (this.changed.size) this.read_changed();
		};
		$(this.page.parent).on("hide", () => {
			this.visible = false;
			frappe.realtime.off("list_update", this.on_change);
		});
		document.addEventListener("visibilitychange", () => {
			if (document.hidden || !this.is_shown()) return;
			if (Date.now() - (this.loaded_at || 0) > EVERY) this.load();
			else if (this.changed.size) this.read_changed();
		});
		setInterval(() => this.is_shown() && this.load(), EVERY);
	}

	is_shown() {
		return this.visible && !document.hidden && !this.editor && !this.opening;
	}

	watched(p) {
		return p.part === "List" ? [p.document_type] : WATCHED[p.part] || [];
	}

	// List views take every listener of this event away when they open, so it is set again each time the page is shown.
	listen() {
		frappe.realtime.off("list_update", this.on_change);
		frappe.realtime.on("list_update", this.on_change);
		const wanted = new Set(((this.layout && this.layout.parts) || []).flatMap((p) => this.watched(p)));
		wanted.forEach((doctype) => frappe.boot.user.can_read.includes(doctype) && frappe.realtime.doctype_subscribe(doctype));
	}

	read_changed() {
		if (this.timer) return;
		const wait = Math.max(SETTLE, AT_MOST_EVERY - (Date.now() - (this.read_at || 0)));
		this.timer = setTimeout(() => {
			this.timer = null;
			if (!this.is_shown()) return; // kept for when the page is looked at again
			const parts = [...this.changed];
			this.changed.clear();
			this.read_at = Date.now();
			parts.forEach((i) => this.layout.parts[i] && this.render_part(this.layout.parts[i], i, this.ticket));
		}, wait);
	}

	load() {
		if (this.editor) return;
		const ticket = (this.ticket = (this.ticket || 0) + 1);
		return frappe.call(this.api + "get_layout").then((r) => {
			if (ticket !== this.ticket || !r.message) return;
			const d = r.message;
			// The frame stays while the layout is the same: what is on the screen is replaced, not blanked first.
			const frame = JSON.stringify([d.today, d.can_change, d.parts]);
			this.layout = d;
			this.loaded_at = Date.now();
			this.changed.clear();
			if (frame !== this.drawn) {
				this.drawn = frame;
				this.render_frame(d);
				this.set_buttons();
				this.listen();
			}
			d.parts.forEach((p, i) => this.render_part(p, i, ticket));
		});
	}

	render_frame(d) {
		const column = (name) =>
			`<div class="wh-column">${d.parts
				.map((p, i) =>
					p.column === name
						? `<section class="wh-part" data-part="${i}" aria-label="${this.esc(p.title)}">
							<div class="wh-head"><h4>${this.esc(p.title)}</h4><span class="wh-count"></span>${this.more_link(p)}</div>
							<div class="wh-content text-muted">${__("Loading")}…</div></section>`
						: ""
				)
				.join("")}</div>`;
		this.$body.html(`<div class="wh-date text-muted">${this.day(d.today)}</div><div class="wh-columns">${["Left", "Center", "Right"].map(column).join("")}</div>`);
	}

	more_link(p) {
		if (p.part === "List") {
			return `<a class="wh-more" href="/desk/${frappe.router.slug(p.document_type)}">${__("All", null, "Workplace Home")}</a>`;
		}
		const to = {
			"Today's Schedule": ["/desk/group-schedule", __("Group Schedule")],
			"Waiting for Me": ["/desk/query-report/My Approval Tasks", __("All", null, "Workplace Home")],
			Announcements: ["/desk/bulletin-board", __("Bulletin Board")],
			"My ToDo": ["/desk/todo", __("All", null, "Workplace Home")],
			"Phone Messages": ["/desk/phone-message?status=Unread", __("All", null, "Workplace Home")],
		}[p.part];
		return to ? `<a class="wh-more" href="${encodeURI(to[0])}">${to[1]}</a>` : "";
	}

	render_part(p, i, ticket) {
		const $part = this.$body.find(`[data-part="${i}"]`);
		const $content = $part.find(".wh-content");
		const show = (html) => {
			// Someone going through the page with the keyboard stays where they are.
			const at = $content[0] && $content[0].contains(document.activeElement) ? $(document.activeElement).attr("href") : null;
			$content.removeClass("text-muted").html(html);
			if (at) $content.find("a").filter((_n, a) => $(a).attr("href") === at).first().trigger("focus");
		};
		if (p.part === "Links") return show(this.links(p.items, "wh-link"));
		if (p.part === "Quick Actions") return show(`<div class="wh-actions">${this.links(p.items, "wh-action")}</div>`);
		if (p.part === "Figures") return this.figures($content, p.items);
		const failed = () => ticket === this.ticket && show(`<div class="wh-failed">${__("This part could not be read. The rest of the page is complete.")}</div>`);
		return frappe.call({ method: this.api + "get_part", args: { part: p.part, rows: p.rows, row: p.row, period: p.period } }).then((r) => {
			if (ticket !== this.ticket) return;
			const d = r.message;
			if (!d || d.failed) return failed();
			const draw = {
				"Today's Schedule": () => (p.period ? this.days(d) : this.schedule(d)),
				"Waiting for Me": () => this.tasks(d, __("Nothing is waiting for you."), true),
				"My Requests": () => this.tasks(d, __("You have no open requests.")),
				Announcements: () => this.posts(d),
				"Department Today": () => this.colleagues(d),
				"My ToDo": () => this.todos(d),
				"Phone Messages": () => this.phone_messages(d),
				List: () => this.listed(d, p.document_type),
			}[p.part];
			const unread = (d.unread_sources || []).length
				? `<div class="wh-failed">${__("Could not read: {0}", [this.esc(d.unread_sources.join(", "))])}</div>`
				: "";
			show(unread + draw());
			const count = !d.total || p.part === "Today's Schedule" ? "" : p.part === "Announcements" ? __("{0} unread", [d.total]) : `${d.total}${d.more ? "+" : ""}`;
			$part.find(".wh-count").text(count);
		}, failed);
	}

	empty(text) {
		return `<div class="text-muted">${text}</div>`;
	}

	rest(d) {
		const n = d.total - d.rows.length;
		return n > 0 ? `<div class="text-muted small">${__("and {0} more", [n])}</div>` : "";
	}

	// What waits for me, read and acted on in a dialog, through the same checks as the form (workplace_portal/approval.py)
	handle(doctype, name) {
		const api = "japan_workplace.workplace_portal.approval.";
		frappe.call({ method: api + "get_task", args: { doctype, name }, freeze: true }).then((r) => {
			const t = r.message;
			if (!t) return;
			const facts = [
				[__("Requested by"), t.requested_by], [__("Amount"), t.amount], [__("Facility"), t.facility],
				[__("Booked Time"), t.when], [__("Category"), t.category], [__("Read by"), t.due_date],
			].filter(([, v]) => v);
			const steps = (t.steps || [])
				.map((s) => `<li>${s.step} ${this.esc(s.type)}　${this.esc(s.approver)}　<span class="text-muted">${this.esc(s.status)}</span>${
					s.comment ? `<div class="text-muted small">${this.esc(s.comment)}</div>` : ""}</li>`)
				.join("");
			const files = (t.attachments || [])
				.map((f) => `<li><a href="${encodeURI(f.file_url)}" target="_blank" rel="noopener">${this.esc(f.file_name)}</a></li>`)
				.join("");
			const LABELS = { approve: __("Approve"), send_back: __("Send Back"), reject: __("Reject"), read: __("Confirm Read") };
			const dialog = new frappe.ui.Dialog({
				title: t.title || t.document,
				size: "large",
				fields: [
					{
						fieldtype: "HTML",
						fieldname: "content",
						options: `<div class="wh-task-detail">
							<div class="text-muted small">${this.esc([__(t.document_type), t.task].join("　"))}</div>
							${facts.length ? `<dl>${facts.map(([k, v]) => `<dt>${this.esc(k)}</dt><dd>${this.esc(v)}</dd>`).join("")}</dl>` : ""}
							<div class="wh-task-body">${t.body || ""}</div>
							${files ? `<h5>${__("Attachments")}</h5><ul>${files}</ul>` : ""}
							${steps ? `<h5>${__("Approval Route")}</h5><ul class="wh-steps">${steps}</ul>` : ""}
							<p><a href="${t.desk_url}">${__("Open the Form")}</a></p></div>`,
					},
					{ fieldtype: "Small Text", fieldname: "comment", label: __("Comment") },
					{
						fieldtype: "HTML",
						fieldname: "actions",
						options: `<div class="wh-task-actions">${t.actions
							.map((a) => `<button class="btn ${a === "approve" || a === "read" ? "btn-primary" : "btn-default"}" data-action="${a}">${LABELS[a]}</button>`)
							.join("")}</div>`,
					},
				],
			});
			dialog.fields_dict.actions.$wrapper.on("click", "[data-action]", (ev) => {
				const action = $(ev.currentTarget).attr("data-action");
				const comment = (dialog.get_value("comment") || "").trim();
				if (["send_back", "reject"].includes(action) && !comment) {
					frappe.msgprint(__("Write the reason"));
					return;
				}
				frappe.confirm(__("Do you want to {0}?", [LABELS[action]]), () =>
					frappe
						.call({ method: api + "act", args: { doctype, name, action, comment, seen: t.modified }, freeze: true })
						.then(() => {
							dialog.hide();
							frappe.show_alert({ message: __("It is done"), indicator: "green" });
							this.load();
						})
				);
			});
			dialog.show();
		});
	}

	form(doctype, name) {
		return `/desk/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}`;
	}

	// 12月15日(火), in the language of the user
	day(value) {
		const [y, m, d] = String(value).slice(0, 10).split("-").map(Number);
		const lang = (frappe.boot.lang || "en").replace("_", "-");
		return new Date(y, m - 1, d).toLocaleDateString(lang, { month: "long", day: "numeric", weekday: "short" });
	}

	// The parts ------------------------------------------------------------------

	days(d) {
		if (!d.rows.length) return this.empty(__("Nothing is scheduled in this period."));
		const days = [...new Set(d.rows.map((e) => String(e.day)))];
		return days.map((day) => `<div class="wh-day text-muted small">${this.day(day)}</div>${this.schedule({ rows: d.rows.filter((e) => String(e.day) === day) }, day)}`).join("");
	}

	listed(d, doctype) {
		if (!d.rows.length) return this.empty(__("There is nothing in this list."));
		const about = (t) => [t.status, t.date && `${d.date_label}：${frappe.datetime.str_to_user(t.date)}`].filter(Boolean).join("　");
		return (
			d.rows.map((t) => `<div class="wh-row"><a href="${this.form(doctype, t.name)}">${this.esc(t.title)}</a><div class="text-muted small">${this.esc(about(t))}</div></div>`).join("") +
			(d.more ? "" : this.rest(d))
		);
	}

	schedule(d, day) {
		if (!d.rows.length) return this.empty(__("Nothing is scheduled today."));
		const now = frappe.datetime.now_datetime();
		const today = day || now.slice(0, 10);
		const at = (v) => (String(v).slice(0, 10) === today ? String(v).slice(11, 16) : "");
		const next = today === now.slice(0, 10) && d.rows.find((e) => !e.all_day && String(e.end) > now);
		return d.rows
			.map((e) => {
				const past = !e.all_day && String(e.end) <= now;
				const time = e.all_day ? __("All Day") : `${at(e.start)}–${at(e.end)}`;
				const title = e.name ? `<a href="${this.form(e.doctype, e.name)}">${this.esc(e.label)}</a>` : this.esc(e.label);
				return `<div class="wh-row wh-event ${e === next ? "wh-next" : ""} ${past ? "text-muted" : ""}">
					<span class="wh-time">${time}</span><span>${title}${e === next ? ` <span class="wh-mark">${String(e.start) <= now ? __("Now", null, "Workplace Home") : __("Next", null, "Workplace Home")}</span>` : ""}${
					e.tentative ? ` <span class="wh-mark">${__("Tentative")}</span>` : ""
				}${e.location ? `<div class="text-muted small">${this.esc(e.location)}</div>` : ""}</span></div>`;
			})
			.join("");
	}

	tasks(d, nothing, can_handle) {
		if (!d.rows.length) return this.empty(nothing);
		return (
			d.rows
				.map(
					(t) => `<div class="wh-row wh-task"><div class="wh-task-text"><a href="${this.form(t.document_type, t.document)}">${this.esc(t.title)}</a>
						<div class="text-muted small">${this.esc([__(t.document_type), t.task, t.current_step].filter(Boolean).join("　"))}</div></div>${
						!can_handle
							? ""
							: `<button class="btn btn-xs btn-default wh-handle" data-task="${encodeURIComponent(JSON.stringify([t.document_type, t.document]))}">${__("Handle Here")}</button>`
					}</div>`
				)
				.join("") + this.rest(d)
		);
	}

	posts(d) {
		if (!d.rows.length) return this.empty(__("There are no posts now."));
		return d.rows
			.map(
				(p) => `<div class="wh-row ${p.unread ? "wh-unread" : ""}">${p.important ? `<span class="wh-mark wh-important">${__("Important")}</span> ` : ""}<a href="/desk/bulletin-board/${encodeURIComponent(p.name)}">${this.esc(p.title)}</a>
					<div class="text-muted small">${frappe.datetime.str_to_user(String(p.publish_on).slice(0, 10))}　${this.esc(p.category)}${p.unread ? `　${__("Unread", null, "Bulletin Post")}` : ""}</div></div>`
			)
			.join("");
	}

	colleagues(d) {
		if (d.no_department) return this.empty(__("No department is set for you."));
		if (!d.rows.length) return this.empty(__("No one is off, at home or out today."));
		return d.rows.map((p) => `<div class="wh-row wh-pair"><span>${this.esc(p.full_name)}</span><span class="text-muted">${this.esc(p.label)}</span></div>`).join("") + this.rest(d);
	}

	phone_messages(d) {
		if (!d.rows.length) return this.empty(__("No phone messages for you."));
		return (
			d.rows
				.map(
					(m) => `<div class="wh-row"><a href="${this.form("Phone Message", m.name)}">${m.unread ? `<b>${this.esc(m.title)}</b>` : this.esc(m.title)}</a>
						<div class="small text-muted">${this.esc(m.request)}　${frappe.datetime.str_to_user(m.received_at)}${m.unread ? `　${__("Unread")}` : ""}</div></div>`
				)
				.join("") + this.rest(d)
		);
	}

	todos(d) {
		if (!d.rows.length) return this.empty(__("You have no open ToDo."));
		return (
			d.rows
				.map(
					(t) => `<div class="wh-row"><a href="${this.form("ToDo", t.name)}">${this.esc(t.text || t.name)}</a>
						${t.date ? `<div class="small ${t.late ? "wh-late" : "text-muted"}">${__("Due")}：${frappe.datetime.str_to_user(t.date)}${t.late ? `　${__("Overdue")}` : ""}</div>` : ""}</div>`
				)
				.join("") + this.rest(d)
		);
	}

	links(items, cls) {
		return items
			.map((l) => {
				const inside = `${l.icon ? `<span class="wh-icon" aria-hidden="true">${frappe.utils.icon(l.icon, "sm")}</span>` : ""}<span>${this.esc(l.label)}</span>`;
				if (l.new) return `<button type="button" class="${cls}" data-new="${encodeURIComponent(l.doctype)}">${inside}</button>`;
				const url = l.url || `/desk/${frappe.router.slug(l.doctype)}`;
				const away = /^\/desk(\/|$)/.test(url) ? "" : ' target="_blank" rel="noopener noreferrer"';
				return `<a class="${cls}" href="${this.esc(url)}"${away}>${inside}</a>`;
			})
			.join("");
	}

	figures($content, cards) {
		$content.empty().removeClass("text-muted");
		new frappe.widget.WidgetGroup({
			container: $content,
			type: "number_card",
			columns: 1,
			options: { allow_sorting: false, allow_create: false, allow_delete: false, allow_hiding: false, allow_edit: false },
			widgets: cards.map((c) => ({ name: c.name, number_card_name: c.name, label: c.label })),
		});
	}

	add_style() {
		if (document.getElementById("workplace-home-style")) return;
		$(`<style id="workplace-home-style">
			.workplace-home { padding: var(--padding-md); }
			.wh-date { margin-bottom: var(--margin-sm); }
			.wh-columns { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--margin-md); align-items: start; }
			.wh-column { display: grid; gap: var(--margin-md); min-width: 0; }
			.wh-part { border: 1px solid var(--border-color); border-radius: var(--border-radius-lg, 10px); padding: var(--padding-md); min-width: 0; }
			.wh-head { display: flex; align-items: baseline; gap: 8px; margin-bottom: var(--margin-sm); }
			.wh-head h4 { margin: 0; font-size: var(--text-base); font-weight: 600; }
			.wh-count { font-size: var(--text-xs); color: var(--text-muted); }
			.wh-more { margin-left: auto; font-size: var(--text-sm); color: var(--text-muted); white-space: nowrap; }
			.wh-row { padding: 7px 0; border-top: 1px solid var(--border-color); overflow-wrap: anywhere; }
			.wh-row:first-child { border-top: 0; }
			.wh-day { margin-top: 10px; padding-bottom: 2px; border-bottom: 1px solid var(--border-color); }
			.wh-day:first-child { margin-top: 0; }
			.wh-day + .wh-row { border-top: 0; }
			.wh-edit-note { border: 1px solid var(--border-color); border-radius: var(--border-radius); background: var(--subtle-fg); padding: 8px 12px; margin-bottom: var(--margin-md); }
			.wh-drop { min-height: 48px; margin-bottom: var(--margin-sm); }
			.wh-edit-part { cursor: grab; }
			.wh-edit-name { overflow-wrap: anywhere; margin-bottom: 8px; }
			.wh-edit-buttons { display: flex; flex-wrap: wrap; gap: 6px; }
			.wh-edit-buttons .btn { min-width: 32px; min-height: 28px; }
			.wh-add { width: 100%; }
			.wh-event { display: grid; grid-template-columns: 92px minmax(0, 1fr); gap: 8px; }
			.wh-time { font-variant-numeric: tabular-nums; }
			.wh-next { font-weight: 600; }
			.wh-next .small { font-weight: normal; }
			.wh-unread > a { font-weight: 600; }
			.wh-pair { display: flex; justify-content: space-between; gap: 8px; }
			.wh-mark { display: inline-block; font-size: var(--text-xs); font-weight: normal; border: 1px solid var(--border-color); border-radius: 4px; padding: 0 5px; }
			.wh-important { color: var(--red-600); border-color: var(--red-300); }
			.wh-late { color: var(--red-600); }
			.wh-failed { border: 1px solid var(--border-color); border-radius: var(--border-radius); background: var(--subtle-fg); padding: 6px 10px; margin-bottom: 6px; color: var(--text-color); }
			.wh-link { display: flex; align-items: center; gap: 8px; padding: 6px 0; width: 100%; border: 0; background: none; text-align: left; color: var(--text-color); overflow-wrap: anywhere; }
			.wh-content .widget-group { margin: 0; }
			.wh-content .widget-group-head { display: none; }
			.wh-content .widget-group-body { grid-template-columns: minmax(0, 1fr) !important; }
			.wh-actions { display: grid; grid-template-columns: repeat(auto-fill, minmax(130px, 1fr)); gap: 8px; }
			.wh-action { display: flex; align-items: center; gap: 8px; min-height: 40px; padding: 6px 10px; border: 1px solid var(--border-color); border-radius: var(--border-radius); background: none; color: var(--text-color); font-size: var(--text-sm); text-align: left; }
			.wh-action:hover, .wh-link:hover { background: var(--subtle-fg); text-decoration: none; }
			.wh-action:focus-visible, .wh-link:focus-visible { outline: 2px solid var(--primary); outline-offset: -2px; }
			[data-theme="dark"] .wh-important, [data-theme="dark"] .wh-late { color: var(--red-300); }
			@media (max-width: 1199px) { .wh-columns { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
			.wh-task { display: flex; gap: var(--margin-sm); align-items: flex-start; }
			.wh-task-text { flex: 1; min-width: 0; }
			.wh-handle { flex: none; }
			.wh-task-detail dl { display: grid; grid-template-columns: auto 1fr; gap: 2px 12px; margin: var(--margin-sm) 0; }
			.wh-task-detail dd { margin: 0; }
			.wh-task-body { overflow-wrap: anywhere; margin: var(--margin-sm) 0; }
			.wh-task-body img { max-width: 100%; height: auto; }
			.wh-task-body table { display: block; overflow-x: auto; }
			.wh-steps { padding-left: 1.2em; }
			.wh-task-actions { display: flex; flex-wrap: wrap; gap: var(--margin-sm); }
			.wh-task-actions .btn { flex: 1 1 30%; min-height: 40px; }
			@media (max-width: 767px) { .wh-columns { grid-template-columns: minmax(0, 1fr); } .workplace-home { padding: var(--padding-sm); } }
		</style>`).appendTo("head");
	}
}
