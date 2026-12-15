// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

// Categories, the posts, and the post that is open. /desk/bulletin-board/<post> opens one. On a narrow screen the list
// and the post take turns.

frappe.pages["bulletin-board"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Bulletin Board"), single_column: true });
	wrapper.board = new BulletinBoard(page);
};

frappe.pages["bulletin-board"].on_page_show = (wrapper) => {
	wrapper.board && wrapper.board.on_show();
};

class BulletinBoard {
	constructor(page) {
		this.page = page;
		this.api = "japan_workplace.bulletin.board.";
		this.esc = (s) => frappe.utils.escape_html(String(s === null || s === undefined ? "" : s));
		this.category = "";
		this.posts = [];
		this.add_style();
		this.$body = $(`<div class="bulletin-board">
			<div class="bb-side"></div><div class="bb-list"></div><div class="bb-post" tabindex="-1"></div></div>`).appendTo(page.main);
		this.$side = this.$body.find(".bb-side");
		this.$list = this.$body.find(".bb-list");
		this.$post = this.$body.find(".bb-post");
		page.set_primary_action(__("New Post"), () => frappe.new_doc("Bulletin Post"), "add");
		page.add_menu_item(__("Posts as a List"), () => frappe.set_route("List", "Bulletin Post"));
		page.add_menu_item(__("Circulation"), () => frappe.set_route("List", "Circulation"));
		if (frappe.user.has_role(["Bulletin Manager", "System Manager"])) page.add_menu_item(__("Bulletin Category"), () => frappe.set_route("List", "Bulletin Category"));
		const reload = () => this.load();
		this.search = page.add_field({ fieldname: "search", label: __("Search the subject and the text"), fieldtype: "Data", change: frappe.utils.debounce(reload, 300) });
		this.unread_only = page.add_field({ fieldname: "unread_only", label: __("Unread Only"), fieldtype: "Check", change: reload });
		this.past = page.add_field({ fieldname: "past", label: __("Past Posts"), fieldtype: "Check", change: reload });
		this.bind();
	}

	on_show() {
		const name = frappe.get_route()[1] || null;
		// Coming back to the page reads the list again; going from post to post does not.
		const moved = this.shown && name !== this.open_name;
		this.shown = true;
		if (!moved || !this.posts.length) this.load();
		name ? this.open(name) : this.close_post();
	}

	load(more) {
		const ticket = (this.ticket = (this.ticket || 0) + 1);
		const args = {
			category: this.category,
			search: this.search.get_value() || "",
			unread_only: this.unread_only.get_value() ? 1 : 0,
			past: this.past.get_value() ? 1 : 0,
			start: more ? this.posts.length : 0,
		};
		return frappe.call(this.api + "get_board", args).then((r) => {
			if (ticket !== this.ticket || !r.message) return;
			const d = r.message;
			this.posts = more ? this.posts.concat(d.posts) : d.posts;
			this.more = d.more;
			this.categories = d.categories;
			this.waiting = d.waiting;
			this.render_side();
			this.render_list();
		});
	}

	// Categories ---------------------------------------------------------------

	render_side() {
		const unread = this.categories.reduce((n, c) => n + c.unread, 0);
		const item = (name, label, n, title) =>
			`<button type="button" class="bb-cat ${name === this.category ? "bb-on" : ""}" data-category="${encodeURIComponent(name)}" title="${this.esc(title)}"
				${name === this.category ? 'aria-current="true"' : ""}><span>${this.esc(label)}</span>${n ? `<span class="bb-count" aria-label="${this.esc(__("{0} unread", [n]))}">${n}</span>` : ""}</button>`;
		const waiting = this.waiting.length
			? `<div class="bb-side-head">${__("Not Published Yet")}</div>${this.waiting
					.map(
						(w) => `<button type="button" class="bb-cat" data-form="${encodeURIComponent(w.name)}"><span>${this.esc(w.title)}</span>
							<span class="text-muted small">${w.return_reason ? __("Sent Back", null, "Bulletin Post") : __(w.status, null, "Bulletin Post")}</span></button>`
					)
					.join("")}`
			: "";
		this.$side.html(
			`<div class="bb-cats">${item("", __("All", null, "Bulletin Post"), unread)}${this.categories.map((c) => item(c.name, c.name, c.unread, c.description)).join("")}</div><div class="bb-waiting">${waiting}</div>`
		);
	}

	// The list -----------------------------------------------------------------

	render_list() {
		if (!this.posts.length) {
			const filtered = this.search.get_value() || this.unread_only.get_value() || this.category;
			this.$list.html(`<div class="bb-empty text-muted">${filtered ? __("No posts match.") : this.past.get_value() ? __("There are no past posts.") : __("There are no posts now.")}</div>`);
			return;
		}
		const rows = this.posts.map((p) => {
			const marks = [
				p.pinned ? `<span class="bb-mark">${__("Pinned")}</span>` : "",
				p.important ? `<span class="bb-mark bb-important">${__("Important")}</span>` : "",
				p.mine ? `<span class="bb-mark">${__("Sent by you")}</span>` : "",
			].join("");
			return `<button type="button" class="bb-row ${p.unread ? "bb-unread" : ""} ${p.name === this.open_name ? "bb-on" : ""}" data-post="${encodeURIComponent(p.name)}">
				<span class="bb-title">${p.unread ? `<span class="bb-dot" role="img" aria-label="${this.esc(__("Unread", null, "Bulletin Post"))}"></span>` : ""}${this.esc(p.title)}</span>
				${marks ? `<span class="bb-marks">${marks}</span>` : ""}
				<span class="bb-snippet text-muted">${this.esc(p.snippet)}</span>
				<span class="bb-meta text-muted">${this.day(p.publish_on)}　${this.esc(p.sender_department || p.sender_name)}　${this.esc(p.category)}</span></button>`;
		});
		this.$list.html(rows.join("") + (this.more ? `<button type="button" class="btn btn-sm btn-default bb-more">${__("Show More")}</button>` : ""));
	}

	day(value) {
		return value ? frappe.datetime.str_to_user(String(value).slice(0, 10)) : "";
	}

	minute(value) {
		return value ? frappe.datetime.str_to_user(String(value)).replace(/(\d+:\d+):\d+/, "$1") : "";
	}

	// One post -----------------------------------------------------------------

	close_post() {
		this.open_name = null;
		this.reading(false);
		this.$list.find(".bb-on").removeClass("bb-on");
		this.$post.html(`<div class="bb-empty text-muted">${__("Choose a post to read it.")}</div>`);
	}

	reading(on) {
		this.$body.toggleClass("bb-reading", on);
		$(this.page.wrapper).toggleClass("bb-reading-page", on);
	}

	open(name) {
		this.open_name = name;
		this.reading(true);
		this.$list.find(".bb-row").each((_i, el) => $(el).toggleClass("bb-on", decodeURIComponent($(el).attr("data-post")) === name));
		return frappe.call({ method: this.api + "open_post", args: { name } }).then(
			(r) => {
				if (this.open_name !== name) return;
				if (!r.message) return this.not_shown();
				this.render_post(r.message);
				this.mark_read(name);
			},
			() => this.open_name === name && this.not_shown()
		);
	}

	not_shown() {
		this.$post.html(`<div class="bb-back-bar"><button type="button" class="btn btn-sm btn-default bb-back">${__("Back to the list")}</button></div>
			<div class="bb-empty text-muted">${__("This post cannot be shown. It may not be for you, or it was deleted.")}</div>`);
	}

	mark_read(name) {
		const p = this.posts.find((x) => x.name === name);
		if (!p || !p.unread) return;
		p.unread = 0;
		const c = this.categories.find((x) => x.name === p.category);
		if (c && c.unread && !this.past.get_value()) c.unread -= 1;
		this.render_side();
		this.render_list();
	}

	render_post(p) {
		const esc = this.esc;
		const note = !p.released
			? __("Not shown to the audience yet")
			: !p.current
			? __("This is a past post")
			: "";
		const files = p.attachments.length
			? `<div class="bb-section"><div class="bb-head">${__("Attachments")}</div>${p.attachments
					.map((f) => `<a class="bb-file" href="${esc(encodeURI(decodeURI(f.file_url)))}?fid=${encodeURIComponent(f.name)}" target="_blank" rel="noopener">${esc(f.file_name)}</a>`)
					.join("")}</div>`
			: "";
		const comments = p.comments
			.map(
				(c) => `<div class="bb-comment"><div class="text-muted small">${esc(c.comment_by || c.comment_email)}　${this.minute(c.creation)}</div>
					<div class="ql-editor read-mode">${c.content}</div></div>`
			)
			.join("");
		const discussion =
			p.allow_comments || p.comments.length
				? `<div class="bb-section"><div class="bb-head">${__("Comments")}</div>${comments}
					${p.allow_comments ? `<textarea class="form-control bb-comment-text" rows="2" aria-label="${esc(__("Comment"))}" placeholder="${esc(__("Write a comment. Everyone who can read the post sees it."))}"></textarea>
					<button type="button" class="btn btn-sm btn-default bb-comment-send">${__("Send Comment")}</button>` : ""}</div>`
				: "";
		const tools = [
			p.readers ? `<button type="button" class="btn btn-xs btn-default bb-readers">${__("Read by {0} of {1}", [p.readers.read, p.readers.total])}</button>` : "",
			p.can_manage || p.can_approve ? `<button type="button" class="btn btn-xs btn-default bb-form">${p.can_approve ? __("Approve or Send Back") : __("Edit")}</button>` : "",
		].join("");
		this.$post.html(`<div class="bb-back-bar"><button type="button" class="btn btn-sm btn-default bb-back">${__("Back to the list")}</button></div>
			${note ? `<div class="bb-note">${note}</div>` : ""}
			<h3 class="bb-post-title">${p.important ? `<span class="bb-mark bb-important">${__("Important")}</span> ` : ""}${esc(p.title)}</h3>
			<div class="bb-post-meta text-muted">${esc([p.sender_department, p.sender_name].filter(Boolean).join(" "))}　${this.minute(p.publish_on)}　${esc(p.category)}<br>
				${__("Audience")}：${esc(p.audience)}${p.expires_on ? `　${__("Show Until")}：${this.day(p.expires_on)}` : ""}</div>
			${tools ? `<div class="bb-tools">${tools}</div>` : ""}
			<div class="bb-content ql-editor read-mode">${p.content || ""}</div>${files}${discussion}`);
		this.$post.scrollTop(0);
	}

	send_comment() {
		const $t = this.$post.find(".bb-comment-text");
		const text = ($t.val() || "").trim();
		if (!text) return;
		const name = this.open_name;
		const $b = this.$post.find(".bb-comment-send").prop("disabled", true);
		frappe
			.call({
				method: "frappe.desk.form.utils.add_comment",
				args: {
					reference_doctype: "Bulletin Post",
					reference_name: name,
					content: `<div>${this.esc(text).replace(/\n/g, "<br>")}</div>`,
					comment_email: frappe.session.user,
					comment_by: frappe.session.user_fullname,
				},
			})
			.then((r) => r.message && this.open_name === name && this.open(name))
			.always(() => $b.prop("disabled", false));
	}

	// Who has read it ----------------------------------------------------------

	show_readers() {
		const name = this.open_name;
		frappe.call(this.api + "get_readers", { name }).then((r) => {
			const d = r.message;
			const esc = this.esc;
			const dialog = new frappe.ui.Dialog({ title: __("Who Has Read It"), size: "large" });
			const groups = d.groups
				.map(
					(g) => `<div class="bb-section"><div class="bb-head">${esc(g.department)}　<span class="text-muted">${g.read.length}/${g.read.length + g.unread.length}</span></div>
						<div class="bb-reader-cols"><div><div class="text-muted small">${__("Not Yet", null, "Bulletin Post")}</div>${g.unread.map((x) => `<div>${esc(x.name)}</div>`).join("") || "−"}</div>
						<div><div class="text-muted small">${__("Read", null, "Bulletin Post")}</div>${
						g.read.map((x) => `<div>${esc(x.name)} <span class="text-muted small">${this.minute(x.on)}</span></div>`).join("") || "−"
					}</div></div></div>`
				)
				.join("");
			const other = d.other_companies.read + d.other_companies.unread;
			$(dialog.body).html(`<div>${__("Read by {0} of {1}", [d.read, d.total])}</div>${groups}
				${other ? `<div class="bb-section text-muted">${__("Other companies: {0} of {1} have read it", [d.other_companies.read, other])}</div>` : ""}`);
			if (d.can_remind && d.read < d.total) {
				dialog.set_primary_action(__("Notify Those Who Have Not Read It"), () => {
					dialog.hide();
					frappe
						.call({ method: "japan_workplace.bulletin.doctype.bulletin_post.bulletin_post.remind", args: { name } })
						.then((q) => !q.exc && frappe.show_alert({ message: __("{0} people are being notified", [q.message]), indicator: "green" }));
				});
			}
			dialog.show();
		});
	}

	bind() {
		const value = (ev, attr) => decodeURIComponent($(ev.currentTarget).attr(attr));
		this.$body
			.on("click", "[data-category]", (ev) => {
				this.category = value(ev, "data-category");
				this.load();
			})
			.on("click", "[data-form]", (ev) => frappe.set_route("Form", "Bulletin Post", value(ev, "data-form")))
			.on("click", "[data-post]", (ev) => {
				const name = value(ev, "data-post");
				name === this.open_name ? this.open(name) : frappe.set_route("bulletin-board", name);
			})
			.on("click", ".bb-more", () => this.load(true))
			.on("click", ".bb-back", () => frappe.set_route("bulletin-board"))
			.on("click", ".bb-form", () => frappe.set_route("Form", "Bulletin Post", this.open_name))
			.on("click", ".bb-readers", () => this.show_readers())
			.on("click", ".bb-comment-send", () => this.send_comment());
	}

	add_style() {
		if (document.getElementById("bulletin-board-style")) return;
		$(`<style id="bulletin-board-style">
			.bulletin-board { display: grid; grid-template-columns: 200px minmax(260px, 360px) minmax(0, 1fr); min-height: 60vh; }
			.bb-side { padding: var(--padding-sm); border-right: 1px solid var(--border-color); }
			.bb-side-head, .bb-head { font-weight: 600; font-size: var(--text-sm); margin: var(--margin-md) 0 var(--margin-xs); }
			.bb-side-head { padding: 0 8px; }
			.bb-cat, .bb-row { display: block; width: 100%; border: 0; background: none; color: var(--text-color); text-align: left; border-radius: var(--border-radius); }
			.bb-cat { display: flex; justify-content: space-between; gap: 8px; padding: 6px 8px; font-size: var(--text-sm); }
			.bb-cat > span:first-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
			.bb-cat > span:last-child:not(:first-child) { flex: none; }
			.bb-cat:hover, .bb-row:hover, .bb-cat.bb-on, .bb-row.bb-on { background: var(--subtle-fg); }
			.bb-cat:focus-visible, .bb-row:focus-visible { outline: 2px solid var(--primary); outline-offset: -2px; }
			.bb-count { background: var(--blue-100); color: var(--blue-700); border-radius: 10px; padding: 0 7px; font-size: var(--text-xs); line-height: 18px; }
			.bb-list { border-right: 1px solid var(--border-color); padding: var(--padding-sm); }
			.bb-row { padding: 10px 8px; border-bottom: 1px solid var(--border-color); border-radius: 0; }
			.bb-row > span { display: block; }
			.bb-title { overflow-wrap: anywhere; }
			.bb-unread .bb-title { font-weight: 700; }
			.bb-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: var(--blue-500); margin-right: 6px; vertical-align: middle; }
			.bb-snippet { font-size: var(--text-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
			.bb-meta { font-size: var(--text-xs); margin-top: 2px; }
			.bb-marks { margin: 2px 0; }
			.bb-mark { display: inline-block; font-size: var(--text-xs); font-weight: normal; border: 1px solid var(--border-color); border-radius: 4px; padding: 0 5px; margin-right: 4px; vertical-align: middle; }
			.bb-important { color: var(--red-600); border-color: var(--red-300); }
			.bb-more { margin: var(--margin-sm) 0; }
			.bb-empty { padding: var(--padding-lg) var(--padding-sm); }
			.bb-post { padding: var(--padding-md) var(--padding-lg); min-width: 0; outline: none; }
			.bb-back-bar { display: none; margin-bottom: var(--margin-sm); }
			.bb-note { border: 1px solid var(--border-color); border-radius: var(--border-radius); padding: 6px 10px; margin-bottom: var(--margin-sm); background: var(--subtle-fg); }
			.bb-post-title { margin: 0 0 6px; overflow-wrap: anywhere; }
			.bb-post-meta { font-size: var(--text-sm); }
			.bb-tools { margin-top: var(--margin-sm); display: flex; gap: 8px; flex-wrap: wrap; }
			.bb-post .bb-content { padding: 0; margin: var(--margin-md) 0; overflow-wrap: anywhere; }
			.bb-content img { max-width: 100%; height: auto; }
			.bb-content table { display: block; overflow-x: auto; }
			.bb-section { border-top: 1px solid var(--border-color); padding: var(--padding-sm) 0; margin-top: var(--margin-sm); }
			.bb-section .bb-head { margin-top: 0; }
			.bb-file { display: block; padding: 3px 0; overflow-wrap: anywhere; }
			.bb-comment { margin-bottom: var(--margin-sm); }
			.bb-comment .ql-editor { padding: 0; }
			.bb-comment-send { margin-top: var(--margin-xs); }
			.bb-reader-cols { display: grid; grid-template-columns: 1fr 1fr; gap: var(--margin-md); }
			[data-theme="dark"] .bb-count { background: var(--blue-800); color: var(--blue-100); }
			[data-theme="dark"] .bb-important { color: var(--red-300); border-color: var(--red-700); }
			@media (max-width: 991px) {
				.bulletin-board { display: block; }
				.bb-side, .bb-list { border-right: 0; }
				.bb-cats { display: flex; overflow-x: auto; gap: 4px; }
				.bb-cats .bb-cat { width: auto; flex: none; }
				.bb-back-bar { display: block; }
				.bb-post { display: none; padding: var(--padding-md); }
				.bb-reading .bb-side, .bb-reading .bb-list { display: none; }
				.bb-reading .bb-post { display: block; }
				.bb-reading-page .page-form { display: none !important; }
			}
		</style>`).appendTo("head");
	}
}
