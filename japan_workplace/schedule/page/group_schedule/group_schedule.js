// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

// People x time for one day, or people x seven days. The server sends only what the viewer may see.

frappe.pages["group-schedule"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Group Schedule"), single_column: true });
	wrapper.schedule = new GroupSchedule(page);
};

frappe.pages["group-schedule"].on_page_show = (wrapper) => {
	wrapper.schedule && wrapper.schedule.on_show();
};

const GS_API = "japan_workplace.schedule.api.";
const GS_SLOT = 30;
// How a person is that day, not what they are doing: shown beside the name, not in the time grid.
const GS_MARKS = ["home", "duty", "half_leave", "whereabouts"];
const esc = (s) => frappe.utils.escape_html(String(s === null || s === undefined ? "" : s));

class GroupSchedule {
	constructor(page) {
		this.page = page;
		this.page_no = 1;
		this.known = {}; // user -> {value, label, description}, the names behind the pickers' values
		this.$body = $('<div class="group-schedule"></div>').appendTo(this.page.main);
		this.add_style();
		this.page.set_primary_action(__("New Schedule"), () => this.new_schedule(), "add");
		this.page.add_inner_button(__("Previous", null, "Facility Booking"), () => this.shift(-1));
		this.page.add_inner_button(__("Today"), () => this.date.set_value(frappe.datetime.get_today()));
		this.page.add_inner_button(__("Next"), () => this.shift(1));
		this.page.add_inner_button(__("Choose People"), () => this.choose_people());
		this.page.add_inner_button(__("Find a Time"), () => this.find_time());
		this.page.add_menu_item(__("Schedule Group"), () => frappe.set_route("List", "Schedule Group"));
		this.page.add_menu_item(__("My Calendar"), () => frappe.set_route("List", "Event", "Calendar", "default"));
		this.page.add_menu_item(__("Facility Availability"), () => frappe.set_route("facility-availability"));
		$(window).on("resize", frappe.utils.debounce(() => this.data && this.narrow() !== this.drawn_narrow && this.render(), 200));
		this.ready = this.load_options().then(() => this.make_filters());
	}

	on_show() {
		this.ready.then(() => {
			// What the employee directory asks for is not in route_options: Frappe writes those into the address, and
			// loading the page again would open the search again.
			frappe.provide("japan_workplace");
			const opts = { ...frappe.route_options, ...japan_workplace.show_schedule };
			frappe.route_options = japan_workplace.show_schedule = null;
			this.hold = true;
			const set = [];
			if (opts.date) set.push(this.date.set_value(opts.date));
			if (opts.view) set.push(this.view.set_value(opts.view));
			Promise.all(set).then(() => {
				this.hold = false;
				this.remember(Object.entries(opts.names || {}).map(([value, label]) => ({ value, label })));
				if (opts.users) this.show_people(opts.users);
				else this.refresh();
				if (opts.find) this.find_time(opts.users);
			});
		});
	}

	load_options() {
		return frappe.call(GS_API + "get_options").then((r) => {
			this.options = r.message;
			this.remember([{ value: this.options.me, label: this.options.my_name }]);
		});
	}

	remember(people) {
		people.forEach((p) => (this.known[p.value] = p));
	}

	who_options() {
		const o = this.options;
		const list = [{ value: "all", label: __("Everyone") }];
		if (this.picked) list.push({ value: "picked", label: __("Chosen people ({0})", [this.picked.length]) });
		o.groups.forEach((g) => list.push({ value: "g:" + g.name, label: "★ " + g.group_name }));
		o.departments.forEach((d) => list.push({ value: "d:" + d.value, label: "　".repeat(d.depth) + d.label }));
		return list;
	}

	make_filters() {
		const changed = () => {
			if (this.hold) return;
			this.page_no = 1;
			this.include_sub.$wrapper.toggle((this.who.get_value() || "").startsWith("d:"));
			this.refresh();
		};
		this.hold = true;
		this.view = this.page.add_field({
			fieldname: "view",
			label: __("View", null, "Facility Booking"),
			fieldtype: "Select",
			options: [
				{ value: "Day", label: __("Day") },
				{ value: "Week", label: __("Week") },
			],
			default: "Day",
			change: changed,
		});
		this.date = this.page.add_field({
			fieldname: "date",
			label: __("Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
			change: changed,
		});
		const mine = this.options.my_department;
		this.who = this.page.add_field({
			fieldname: "who",
			label: __("Whose Schedules"),
			fieldtype: "Select",
			options: this.who_options(),
			default: mine && this.options.departments.some((d) => d.value === mine) ? "d:" + mine : "all",
			change: changed,
		});
		this.include_sub = this.page.add_field({
			fieldname: "include_sub",
			label: __("Include Sub-departments"),
			fieldtype: "Check",
			default: 1,
			change: changed,
		});
		this.include_sub.$wrapper.toggle((this.who.get_value() || "").startsWith("d:"));
		this.hold = false;
	}

	is_week() {
		return this.view.get_value() === "Week";
	}

	narrow() {
		return window.innerWidth < 768;
	}

	shift(n) {
		this.date.set_value(frappe.datetime.add_days(this.date.get_value() || frappe.datetime.get_today(), n * (this.is_week() ? 7 : 1)));
	}

	refresh() {
		if (!this.who || !this.date.get_value()) return;
		const who = this.who.get_value() || "all";
		const args = { start: this.date.get_value(), days: this.is_week() ? 7 : 1, page: this.page_no };
		if (who === "picked" && this.picked) args.users = this.picked;
		else if (who.startsWith("g:")) args.group = who.slice(2);
		else if (who.startsWith("d:")) Object.assign(args, { department: who.slice(2), include_sub: this.include_sub.get_value() ? 1 : 0 });
		// Only the last request is drawn: an earlier, slower one must not replace it.
		const ticket = (this.ticket = (this.ticket || 0) + 1);
		return frappe.call(GS_API + "get_schedule", args).then((r) => {
			if (ticket !== this.ticket || !r.message) return;
			this.data = r.message;
			this.remember(r.message.people.map((p) => ({ value: p.user, label: p.full_name, description: p.department })));
			this.render();
		});
	}

	// Drawing ------------------------------------------------------------------

	render() {
		const d = this.data;
		this.drawn_narrow = this.narrow();
		this.$body.empty();
		if (d.failed.length) {
			$(`<div class="alert alert-warning">${esc(
				__("Could not read: {0}. Someone who looks free may be busy.", [d.failed.join(", ")])
			)}</div>`).appendTo(this.$body);
		}
		if (d.dates.length === 1) $(`<div class="gs-day">${this.day_label(d.dates[0])}</div>`).appendTo(this.$body);
		if (!d.people.length) {
			$(`<div class="text-muted gs-empty">${__("No one to show. Choose another department, a group, or people.")}</div>`).appendTo(this.$body);
			return;
		}
		const html = this.drawn_narrow ? this.as_list() : d.dates.length === 1 ? this.as_day() : this.as_week();
		this.$body.append(html + this.pager() + this.legend());
		this.bind();
	}

	of(user, date) {
		return this.data.entries.filter((e) => e.person === user && (!date || e.date === date));
	}

	as_day() {
		const { start, end, people, dates } = this.data;
		const hours = [];
		for (let m = start; m < end; m += 60) hours.push(m);
		const width = 100 / hours.length;
		const head = hours.map((m) => `<span class="gs-hour" style="width:${width}%">${m / 60}</span>`).join("");
		const rows = people.map((p) => {
			const all = this.of(p.user, dates[0]);
			const bars = all.filter((e) => !GS_MARKS.includes(e.kind));
			const lanes = this.lanes(bars);
			const html = bars
				.map((e) => {
					const from = e.all_day ? start : Math.max(e.start, start);
					const to = e.all_day ? end : Math.min(e.end, end);
					const left = ((from - start) / (end - start)) * 100;
					return this.entry_html(e, `left:${left}%;width:${((to - from) / (end - start)) * 100}%;top:${e.lane * 26 + 2}px`, "gs-bar");
				})
				.join("");
			return `<div class="gs-row">${this.name_html(p, all)}
				<div class="gs-track gs-free" data-user="${encodeURIComponent(p.user)}" data-date="${dates[0]}"
					style="min-height:${Math.max(lanes, 1) * 26 + 8}px;background-size:${width}% 100%">${html}</div></div>`;
		});
		return `<div class="gs-scroll"><div class="gs-grid" style="min-width:${180 + hours.length * 60}px">
			<div class="gs-row gs-head"><div class="gs-name"></div><div class="gs-track">${head}</div></div>${rows.join("")}</div></div>`;
	}

	lanes(bars) {
		// Entries that overlap are drawn under each other.
		const ends = [];
		bars.sort((a, b) => (b.all_day ? 1 : 0) - (a.all_day ? 1 : 0) || a.start - b.start || b.end - a.end);
		bars.forEach((e) => {
			const from = e.all_day ? 0 : e.start;
			let lane = ends.findIndex((x) => x <= from);
			if (lane < 0) lane = ends.length;
			ends[lane] = e.all_day ? 24 * 60 : e.end;
			e.lane = lane;
		});
		return ends.length;
	}

	as_week() {
		const { people, dates, holidays } = this.data;
		const today = frappe.datetime.get_today();
		const head = dates
			.map((d) => `<th class="${d in holidays ? "gs-holiday" : ""} ${d === today ? "gs-today" : ""}">${this.day_label(d, true)}</th>`)
			.join("");
		const rows = people
			.map((p) => {
				const cells = dates
					.map((d) => {
						const items = this.of(p.user, d).map((e) => this.entry_html(e, "", "gs-item", true)).join("");
						return `<td class="gs-free ${d in holidays ? "gs-holiday" : ""}" data-user="${encodeURIComponent(p.user)}" data-date="${d}">${items}</td>`;
					})
					.join("");
				return `<tr><th class="gs-name">${this.name_inner(p, [])}</th>${cells}</tr>`;
			})
			.join("");
		return `<div class="gs-scroll"><table class="gs-week"><thead><tr><th class="gs-name"></th>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
	}

	as_list() {
		// Narrow screens: one block per person, entries as lines.
		const { people, dates } = this.data;
		return people
			.map((p) => {
				const lines = dates
					.map((d) => {
						const items = this.of(p.user, d).map((e) => this.entry_html(e, "", "gs-item", true)).join("");
						if (!items && dates.length > 1) return "";
						return `${dates.length > 1 ? `<div class="text-muted small">${this.day_label(d)}</div>` : ""}${
							items || `<div class="text-muted small">${__("Nothing scheduled")}</div>`
						}`;
					})
					.join("");
				return `<div class="gs-card"><div class="gs-card-head"><div>${this.name_inner(p, [])}</div>
					<button class="btn btn-xs btn-default gs-add" data-user="${encodeURIComponent(p.user)}" data-date="${dates[0]}">${__("Add")}</button></div>
					${lines || `<div class="text-muted small">${__("Nothing scheduled")}</div>`}</div>`;
			})
			.join("");
	}

	name_html(p, entries) {
		return `<div class="gs-name">${this.name_inner(p, entries)}</div>`;
	}

	name_inner(p, entries) {
		const marks = entries
			.filter((e) => GS_MARKS.includes(e.kind))
			.map((e) => `<span class="gs-mark">${esc(e.label)}</span>`)
			.join("");
		const department = p.department ? esc(p.department) + (p.concurrent ? " " + __("(concurrent post)") : "") : "";
		return `<span class="${p.me ? "gs-me" : ""}">${esc(p.full_name)}</span>${marks}<div class="text-muted small">${department}</div>`;
	}

	time_text(e) {
		return e.all_day ? __("All Day") : `${this.hhmm(e.start)}–${this.hhmm(e.end)}`;
	}

	entry_html(e, style, cls, with_time) {
		const mark = GS_MARKS.includes(e.kind);
		const label = (e.tentative ? __("(Tentative)") + " " : "") + (e.label || "");
		const kind = mark ? "gs-marked" : e.kind === "leave" ? "gs-leave" : e.tentative ? "gs-tentative" : e.name ? "gs-open" : "gs-busy";
		const title = [mark || e.kind === "leave" ? "" : this.time_text(e), label, e.location, e.busy ? "" : __("Free", null, "Group Schedule")].filter(Boolean).join(" / ");
		const time = with_time && !mark && e.kind !== "leave" ? `<span class="gs-time">${this.time_text(e)}</span> ` : "";
		const text = time + esc(label);
		// What the viewer may open is a button; the rest is only text.
		return e.name
			? `<button type="button" class="${cls} ${kind}" style="${style}" title="${esc(title)}"
				data-doctype="${esc(e.doctype)}" data-name="${encodeURIComponent(e.name)}">${text}</button>`
			: `<span class="${cls} ${kind}" style="${style}" title="${esc(title)}">${text}</span>`;
	}

	pager() {
		const { page, pages, total } = this.data;
		if (pages < 2) return "";
		return `<div class="gs-pager"><button class="btn btn-xs btn-default" data-page="${page - 1}" ${page < 2 ? "disabled" : ""}>${__("Previous", null, "Facility Booking")}</button>
			<span class="text-muted">${__("{0} / {1} pages, {2} people", [page, pages, total])}</span>
			<button class="btn btn-xs btn-default" data-page="${page + 1}" ${page >= pages ? "disabled" : ""}>${__("Next")}</button></div>`;
	}

	legend() {
		return `<div class="gs-legend text-muted">
			<span><i class="gs-swatch gs-open"></i>${__("You can open it")}</span><span><i class="gs-swatch gs-busy"></i>${__("Others", null, "Group Schedule")}</span>
			<span><i class="gs-swatch gs-tentative"></i>${__("Tentative")}</span><span><i class="gs-swatch gs-leave"></i>${__("Day Off")}</span>
			${this.drawn_narrow ? "" : `<span>${__("Click a free time to add a schedule.")}</span>`}</div>`;
	}

	bind() {
		const user_of = (el) => decodeURIComponent($(el).attr("data-user"));
		this.$body.find("[data-doctype]").on("click", (ev) => {
			ev.stopPropagation();
			const $e = $(ev.currentTarget);
			frappe.set_route("Form", $e.attr("data-doctype"), decodeURIComponent($e.attr("data-name")));
		});
		this.$body.find("[data-page]").on("click", (ev) => {
			this.page_no = cint($(ev.currentTarget).attr("data-page"));
			this.refresh();
		});
		this.$body.find(".gs-add").on("click", (ev) => this.new_schedule(user_of(ev.currentTarget), $(ev.currentTarget).attr("data-date")));
		this.$body.find(".gs-free").on("click", (ev) => {
			if (ev.target !== ev.currentTarget) return; // an entry, not the free space
			const $t = $(ev.currentTarget);
			let minute = null;
			if ($t.hasClass("gs-track")) {
				const box = ev.currentTarget.getBoundingClientRect();
				const { start, end } = this.data;
				minute = start + Math.floor((((ev.clientX - box.left) / box.width) * (end - start)) / GS_SLOT) * GS_SLOT;
			}
			this.new_schedule(user_of($t), $t.attr("data-date"), minute);
		});
	}

	// People -------------------------------------------------------------------

	people_field(fieldname, label, extra) {
		return {
			fieldname,
			label,
			fieldtype: "MultiSelectPills",
			placeholder: __("Type a name or a department"),
			get_data: (txt) => {
				// Nothing until something is typed: the list would open again after each pick and cover the next field.
				if (!txt) return [];
				return frappe.call(GS_API + "search_people", { txt }).then((r) => {
					this.remember(r.message || []);
					return (r.message || []).map((p) => ({ value: p.value, label: esc(p.label), description: esc(p.description) }));
				});
			},
			...extra,
		};
	}

	set_people(dialog, fieldname, users) {
		// The control knows the names of the last search only, and prints them as HTML.
		const f = dialog.fields_dict[fieldname];
		f.get_label = (user) => esc((this.known[user] || {}).label || user);
		return dialog.set_value(fieldname, users);
	}

	show_people(users) {
		this.picked = users;
		this.who.df.options = this.who_options();
		this.who.refresh();
		this.page_no = 1;
		if (this.who.get_value() === "picked") this.refresh();
		else this.who.set_value("picked");
	}

	choose_people() {
		const d = new frappe.ui.Dialog({
			title: __("Choose People"),
			fields: [
				this.people_field("people", __("People"), { reqd: 1 }),
				{ fieldname: "group_name", fieldtype: "Data", label: __("Save as a group named"), description: __("Optional. Leave empty to show them once.") },
				{ fieldname: "shared", fieldtype: "Check", label: __("Shared with Everyone"), depends_on: "group_name" },
			],
			primary_action_label: __("Show"),
			primary_action: (v) => {
				if (!v.people || !v.people.length) return;
				if (!v.group_name) {
					d.hide();
					this.show_people(v.people);
					return;
				}
				frappe.db
					.insert({ doctype: "Schedule Group", group_name: v.group_name, shared: v.shared, members: v.people.map((user) => ({ user })) })
					.then((doc) => {
						d.hide();
						return this.load_options().then(() => {
							this.who.df.options = this.who_options();
							this.who.refresh();
							this.who.set_value("g:" + doc.name);
						});
					});
			},
		});
		this.set_people(d, "people", this.picked || []);
		d.show();
	}

	// Finding a time -----------------------------------------------------------

	find_time(users) {
		// Start from the people on screen when they were chosen as a set; a department is usually too many.
		const who = this.who.get_value() || "";
		const shown = (who === "picked" || who.startsWith("g:")) && this.data ? this.data.people : [];
		const from = this.date.get_value() > frappe.datetime.get_today() ? this.date.get_value() : frappe.datetime.get_today();
		const d = new frappe.ui.Dialog({
			title: __("Find a Time"),
			size: "large",
			fields: [
				this.people_field("required", __("Required People"), { description: __("Besides you.") }),
				{ fieldtype: "Column Break" },
				this.people_field("optional", __("Optional People"), { description: __("A time is offered even if they are busy.") }),
				{ fieldtype: "Section Break", hide_border: 1 },
				{
					fieldname: "minutes",
					fieldtype: "Select",
					label: __("Length", null, "Group Schedule"),
					default: "60",
					options: [15, 30, 45, 60, 90, 120, 180, 240, 300, 360, 420, 480].map((m) => ({ value: String(m), label: this.length_text(m) })),
				},
				{ fieldtype: "Column Break" },
				{ fieldname: "from_date", fieldtype: "Date", label: __("From Date"), reqd: 1, default: from },
				{ fieldtype: "Column Break" },
				{ fieldname: "to_date", fieldtype: "Date", label: __("To Date"), reqd: 1, default: frappe.datetime.add_days(from, 6) },
				{ fieldtype: "Section Break", hide_border: 1 },
				{ fieldname: "from_time", fieldtype: "Time", label: __("From Time"), default: this.options.work_start },
				{ fieldtype: "Column Break" },
				{ fieldname: "to_time", fieldtype: "Time", label: __("To Time"), default: this.options.work_end },
				{ fieldtype: "Column Break" },
				{ fieldname: "skip_lunch", fieldtype: "Check", label: __("Leave Out the Lunch Break"), default: 1 },
				{ fieldtype: "Section Break", hide_border: 1 },
				{
					fieldname: "facility_type",
					fieldtype: "Select",
					label: __("Facility to Book"),
					options: [{ value: "", label: __("None", null, "Group Schedule") }].concat(
						["Meeting Room", "Equipment", "Vehicle", "Other"].map((t) => ({ value: t, label: __(t) }))
					),
				},
				{ fieldtype: "Column Break" },
				{ fieldname: "capacity", fieldtype: "Int", label: __("For How Many People"), depends_on: "facility_type" },
				{ fieldtype: "Section Break" },
				{ fieldname: "result", fieldtype: "HTML" },
			],
			primary_action_label: __("Search"),
			primary_action: () => search(),
		});
		const $result = d.fields_dict.result.$wrapper;
		let last_day = null;
		const search = (after) => {
			const v = d.get_values();
			if (!v) return;
			const asked = { required: v.required || [], optional: v.optional || [] };
			const facility = v.facility_type || null;
			return frappe
				.call({
					method: GS_API + "find_time",
					args: {
						...asked,
						minutes: v.minutes,
						from_date: v.from_date,
						to_date: v.to_date,
						from_time: v.from_time,
						to_time: v.to_time,
						skip_lunch: v.skip_lunch ? 1 : 0,
						facility_type: facility,
						capacity: facility ? cint(v.capacity) : 0,
						after: after || "",
					},
					freeze: true,
				})
				.then((r) => r.message && draw(r.message, asked, !!facility, !!after));
		};
		const draw = (found, asked, with_facility, more) => {
			if (!more) $result.empty();
			$result.find(".gs-more").remove();
			const $part = $(this.found_html(found, with_facility, more ? last_day : null)).appendTo($result);
			if (found.slots.length) last_day = found.slots[found.slots.length - 1].start.slice(0, 10);
			$part.find("[data-slot]").on("click", (ev) => {
				const slot = found.slots[cint($(ev.currentTarget).attr("data-slot"))];
				const room = $(ev.currentTarget).attr("data-room");
				this.new_schedule(null, slot.start.slice(0, 10), null, {
					start: slot.start,
					end: slot.end,
					participants: asked.required.concat(asked.optional),
					facility: room === undefined ? null : slot.facilities[cint(room)].name,
					saved: () => d.hide(),
				});
			});
			$part.find(".gs-more").on("click", () => search(found.slots[found.slots.length - 1].start));
			if (!more && $part[0]) $part[0].scrollIntoView({ block: "nearest" });
		};
		this.set_people(d, "required", (users || shown.map((p) => p.user)).filter((u) => u !== this.options.me));
		this.set_people(d, "optional", []);
		d.show();
		return d;
	}

	length_text(minutes) {
		if (minutes < 60) return __("{0} minutes", [minutes]);
		return minutes % 60 ? __("{0} hours {1} minutes", [Math.floor(minutes / 60), minutes % 60]) : __("{0} hours", [minutes / 60]);
	}

	found_html(found, with_facility, continued) {
		const notes = found.warnings.map((w) => `<div class="alert alert-warning small">${esc(w)}</div>`);
		if (found.almost && !continued) {
			notes.push(`<div class="alert alert-warning small">${__("There is no time when everyone required is free. These are the times that only one of them cannot make.")}</div>`);
		}
		if (!found.slots.length) {
			notes.push(`<div class="text-muted">${__("No free time was found. Try a longer period, other hours or a shorter length.")}</div>`);
		}
		let day = continued;
		const rows = found.slots.map((s, i) => {
			const date = s.start.slice(0, 10);
			const head = date === day ? "" : `<div class="gs-found-day">${this.day_label(date)}</div>`;
			day = date;
			const time = `${s.start.slice(11, 16)}–${s.end.slice(11, 16)}`;
			const info = [
				s.busy.length && __("Cannot make it: {0}", [s.busy.join(", ")]),
				s.optional_busy.length && __("Optional, busy: {0}", [s.optional_busy.join(", ")]),
				s.half_day.length && __("Half day off: {0}", [s.half_day.join(", ")]),
			].filter(Boolean);
			const rooms = s.facilities
				.map((f, j) => `<button type="button" class="btn btn-xs btn-default" data-slot="${i}" data-room="${j}">${esc(f.name)}${
					f.approval ? ` <span class="text-muted">${__("needs approval")}</span>` : ""
				}</button>`)
				.join("");
			return `${head}<div class="gs-found">${
				with_facility ? `<span class="gs-found-time">${time}</span>${rooms}` : `<button type="button" class="btn btn-xs btn-default gs-found-time" data-slot="${i}">${time}</button>`
			}<span class="text-muted small">${esc(info.join(" / "))}</span></div>`;
		});
		const next = found.more ? `<button type="button" class="btn btn-xs btn-default gs-more">${__("Show Later Times")}</button>` : "";
		return `<div>${notes.join("")}${rows.join("")}${next}</div>`;
	}

	// Adding -------------------------------------------------------------------

	new_schedule(user, date, minute, preset = {}) {
		date = date || this.date.get_value() || frappe.datetime.get_today();
		if (minute === null || minute === undefined) {
			// The next full hour today, nine o'clock on another day.
			const now = new Date().getHours() + 1;
			minute = date === frappe.datetime.get_today() && now < 23 ? now * 60 : 9 * 60;
		}
		const at = (m) => (m >= 24 * 60 ? `${frappe.datetime.add_days(date, 1)} 00:00:00` : `${date} ${this.hhmm(m)}:00`);
		const defaults = { "Busy Only": __("Busy Only"), "Show Title": __("Show Title") };
		const notice = () => {
			const facility = d.get_value("facility");
			const hidden = (d.get_value("visibility") || this.options.default_visibility) !== "Show Title";
			d.fields_dict.notice.$wrapper.html(
				facility && hidden
					? `<div class="alert alert-warning small">${__("The subject will be visible on the facility screens to everyone who can use this facility.")}</div>`
					: ""
			);
		};
		const d = new frappe.ui.Dialog({
			title: __("New Schedule"),
			fields: [
				{ fieldname: "subject", fieldtype: "Data", label: __("Subject"), reqd: 1 },
				{ fieldname: "all_day", fieldtype: "Check", label: __("All Day"), depends_on: "eval:!doc.facility" },
				{ fieldtype: "Section Break", hide_border: 1 },
				{ fieldname: "start", fieldtype: "Datetime", label: __("Starts"), default: preset.start || at(minute), depends_on: "eval:!doc.all_day", mandatory_depends_on: "eval:!doc.all_day" },
				{ fieldname: "start_date", fieldtype: "Date", label: __("Starts"), default: date, depends_on: "all_day", mandatory_depends_on: "all_day" },
				{ fieldtype: "Column Break" },
				{ fieldname: "end", fieldtype: "Datetime", label: __("Ends"), default: preset.end || at(minute + 60), depends_on: "eval:!doc.all_day", mandatory_depends_on: "eval:!doc.all_day" },
				{ fieldname: "end_date", fieldtype: "Date", label: __("Ends"), default: date, depends_on: "all_day", mandatory_depends_on: "all_day" },
				{ fieldtype: "Section Break" },
				this.people_field("participants", __("Participants"), { description: __("Besides you. They see the subject and are notified.") }),
				{ fieldtype: "Section Break" },
				{
					fieldname: "facility",
					fieldtype: "Link",
					options: "Facility",
					label: __("Facility"),
					get_query: () => ({ filters: { disabled: 0 } }),
					default: preset.facility || "",
					depends_on: "eval:!doc.all_day",
					change: notice,
				},
				{ fieldname: "location", fieldtype: "Data", label: __("Location"), depends_on: "eval:!doc.facility" },
				{ fieldtype: "Column Break" },
				{
					fieldname: "visibility",
					fieldtype: "Select",
					label: __("Shown to Colleagues"),
					options: [
						{ value: "", label: __("Default ({0})", [defaults[this.options.default_visibility]]) },
						{ value: "Busy Only", label: defaults["Busy Only"] },
						{ value: "Show Title", label: defaults["Show Title"] },
					],
					change: notice,
				},
				{ fieldname: "show_as_free", fieldtype: "Check", label: __("Show as Free") },
				{ fieldtype: "Section Break" },
				{ fieldname: "notice", fieldtype: "HTML" },
				{ fieldname: "description", fieldtype: "Small Text", label: __("Description") },
			],
			primary_action_label: __("Save"),
			primary_action: (v) => {
				const all_day = v.all_day && !v.facility;
				frappe
					.call({
						method: GS_API + "create_schedule",
						args: {
							subject: v.subject,
							all_day: all_day ? 1 : 0,
							start: all_day ? v.start_date : v.start,
							end: all_day ? v.end_date : v.end,
							participants: v.participants || [],
							visibility: v.visibility || "",
							show_as_free: v.show_as_free ? 1 : 0,
							facility: all_day ? null : v.facility,
							location: v.facility ? null : v.location,
							description: v.description,
						},
						freeze: true,
					})
					.then((r) => {
						if (!r.message) return;
						d.hide();
						if (preset.saved) preset.saved();
						const waiting = r.message.status === "Pending Approval";
						frappe.show_alert({
							message: waiting ? __("Saved. The facility is waiting for approval.") : __("Saved"),
							indicator: waiting ? "orange" : "green",
						});
						this.refresh();
					});
			},
		});
		this.set_people(d, "participants", preset.participants || (user && user !== this.options.me ? [user] : []));
		d.show();
		notice();
		return d;
	}

	// Small things -------------------------------------------------------------

	hhmm(m) {
		return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
	}

	day_label(date, short) {
		const d = frappe.datetime.str_to_obj(date);
		const lang = frappe.boot.lang || "en";
		const weekday = d.toLocaleDateString(lang, { weekday: "short" });
		const text = short ? `${d.getMonth() + 1}/${d.getDate()}` : frappe.datetime.str_to_user(date);
		const holiday = ((this.data || {}).holidays || {})[date];
		return `${text}(${weekday})${holiday === undefined ? "" : ` <span class="gs-holiday-name">${esc(holiday || __("Holiday"))}</span>`}`;
	}

	add_style() {
		if (document.getElementById("group-schedule-style")) return;
		$(`<style id="group-schedule-style">
			.group-schedule { padding: var(--padding-md); }
			.gs-day { margin-bottom: var(--margin-sm); }
			.gs-empty { padding: var(--padding-lg) 0; }
			.gs-scroll { overflow-x: auto; border: 1px solid var(--border-color); border-radius: var(--border-radius); }
			.gs-row { display: flex; border-bottom: 1px solid var(--border-color); }
			.gs-row:last-child { border-bottom: 0; }
			.gs-name { position: sticky; left: 0; z-index: 2; flex: 0 0 180px; width: 180px; padding: 4px 8px; background: var(--card-bg); border-right: 1px solid var(--border-color); font-weight: normal; text-align: left; vertical-align: top; }
			.gs-me { font-weight: bold; }
			.gs-track { position: relative; flex: 1 1 auto; background-image: linear-gradient(to right, var(--border-color) 1px, transparent 1px); }
			.gs-head .gs-track { display: flex; background-image: none; }
			.gs-hour { font-size: var(--text-xs); color: var(--text-muted); padding: 2px 4px; border-left: 1px solid var(--border-color); }
			.gs-free { cursor: pointer; }
			.gs-track.gs-free:hover { background-color: var(--subtle-fg); }
			.gs-bar, .gs-item { font-size: var(--text-xs); line-height: 1.4; border: 1px solid transparent; border-radius: 4px; padding: 2px 6px; color: var(--text-color); text-align: left; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; cursor: default; }
			.gs-bar { position: absolute; height: 24px; }
			.gs-item { display: block; width: 100%; margin-bottom: 2px; }
			button.gs-bar, button.gs-item { cursor: pointer; }
			.gs-open { background: var(--blue-100); border-color: var(--blue-200); }
			.gs-busy { background: var(--gray-200); border-color: var(--gray-300); }
			.gs-tentative { background: var(--yellow-50); border: 1px dashed var(--yellow-500); }
			.gs-leave { background: repeating-linear-gradient(45deg, var(--gray-100), var(--gray-100) 6px, var(--gray-200) 6px, var(--gray-200) 12px); border-color: var(--gray-300); }
			.gs-mark, .gs-marked { color: var(--text-muted); }
			.gs-mark { font-size: var(--text-xs); border: 1px solid var(--border-color); border-radius: 4px; padding: 0 4px; margin-left: 6px; }
			.gs-time { color: var(--text-muted); }
			.gs-week { width: 100%; min-width: 1000px; table-layout: fixed; border-collapse: collapse; }
			.gs-week th, .gs-week td { border-bottom: 1px solid var(--border-color); border-left: 1px solid var(--border-color); padding: 4px; vertical-align: top; font-weight: normal; }
			.gs-week thead th { font-size: var(--text-sm); }
			.gs-week td { height: 48px; }
			.gs-week td:hover { background: var(--subtle-fg); }
			.gs-week .gs-today { font-weight: bold; }
			.gs-holiday { background: var(--subtle-fg); }
			.gs-holiday-name { color: var(--red-500); font-size: var(--text-xs); }
			.gs-card { border: 1px solid var(--border-color); border-radius: var(--border-radius); padding: 8px 10px; margin-bottom: 8px; }
			.gs-card-head { display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 4px; }
			.gs-card .gs-item { padding: 6px 8px; font-size: var(--text-sm); white-space: normal; }
			.gs-found-day { margin: var(--margin-sm) 0 4px; font-weight: bold; }
			.gs-found { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 3px 0; }
			.gs-found-time { min-width: 96px; font-variant-numeric: tabular-nums; }
			.gs-more { margin-top: var(--margin-sm); }
			.gs-pager { margin-top: var(--margin-sm); display: flex; gap: 8px; align-items: center; }
			.gs-legend { margin-top: var(--margin-sm); font-size: var(--text-xs); display: flex; gap: 14px; flex-wrap: wrap; }
			.gs-swatch { display: inline-block; width: 14px; height: 14px; border: 1px solid var(--border-color); border-radius: 3px; margin-right: 4px; vertical-align: middle; }
			[data-theme="dark"] .gs-open { background: var(--blue-900); border-color: var(--blue-700); }
			[data-theme="dark"] .gs-busy { background: var(--gray-700); border-color: var(--gray-600); }
			[data-theme="dark"] .gs-tentative { background: transparent; }
			[data-theme="dark"] .gs-leave { background: var(--gray-800); border-color: var(--gray-600); }
		</style>`).appendTo("head");
	}
}
