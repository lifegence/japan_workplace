// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

// Facilities x time slots for one day. Click a free slot to book it, click a booking to open it.

frappe.pages["facility-availability"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Facility Availability"),
		single_column: true,
	});
	wrapper.availability = new FacilityAvailability(page);
};

frappe.pages["facility-availability"].on_page_show = (wrapper) => {
	wrapper.availability && wrapper.availability.apply_route_options();
};

const FA_API = "japan_workplace.facility_booking.page.facility_availability.facility_availability.";

class FacilityAvailability {
	constructor(page) {
		this.page = page;
		this.make_filters();
		this.page.set_primary_action(__("New Booking"), () => frappe.new_doc("Facility Booking"), "add");
		this.page.add_inner_button(__("Previous", null, "Facility Booking"), () => this.shift(-1));
		this.page.add_inner_button(__("Today"), () => this.date.set_value(frappe.datetime.get_today()));
		this.page.add_inner_button(__("Next"), () => this.shift(1));
		this.page.add_menu_item(__("Bookings Calendar"), () =>
			frappe.set_route("List", "Facility Booking", "Calendar", "default")
		);
		this.page.add_menu_item(__("Facility"), () => frappe.set_route("List", "Facility"));
		this.$body = $('<div class="facility-availability"></div>').appendTo(this.page.main);
		this.add_style();
		this.apply_route_options();
	}

	make_filters() {
		const refresh = () => this.refresh();
		this.mode = this.page.add_field({
			fieldname: "mode",
			label: __("View", null, "Facility Booking"),
			fieldtype: "Select",
			options: [
				{ value: "Day", label: __("Day (all facilities)") },
				{ value: "Week", label: __("Week (one facility)") },
			],
			default: "Day",
			change: () => {
				this.toggle_fields();
				refresh();
			},
		});
		this.facility = this.page.add_field({
			fieldname: "facility",
			label: __("Facility"),
			fieldtype: "Link",
			options: "Facility",
			change: refresh,
		});
		this.date = this.page.add_field({
			fieldname: "date",
			label: __("Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
			change: refresh,
		});
		this.facility_type = this.page.add_field({
			fieldname: "facility_type",
			label: __("Facility Type"),
			fieldtype: "Select",
			options: [
				{ value: "", label: "" },
				{ value: "Meeting Room", label: __("Meeting Room") },
				{ value: "Equipment", label: __("Equipment") },
				{ value: "Vehicle", label: __("Vehicle") },
				{ value: "Other", label: __("Other") },
			],
			change: refresh,
		});
		this.company = this.page.add_field({
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			change: refresh,
		});
		this.location = this.page.add_field({
			fieldname: "location",
			label: __("Location"),
			fieldtype: "Data",
			change: refresh,
		});
		this.toggle_fields();
	}

	is_week() {
		return this.mode.get_value() === "Week";
	}

	toggle_fields() {
		const week = this.is_week();
		this.facility.$wrapper.toggle(week);
		[this.facility_type, this.company, this.location].forEach((f) => f.$wrapper.toggle(!week));
	}

	apply_route_options() {
		const opts = frappe.route_options || {};
		frappe.route_options = null;
		let changed = false;
		if (opts.facility && !opts.mode) opts.mode = "Week";
		for (const key of ["mode", "facility", "date", "facility_type", "company", "location"]) {
			if (opts[key] !== undefined && this[key].get_value() !== opts[key]) {
				this[key].set_value(opts[key]);
				changed = true;
			}
		}
		this.toggle_fields();
		if (!changed) this.refresh();
	}

	shift(days) {
		const d = this.date.get_value() || frappe.datetime.get_today();
		this.date.set_value(frappe.datetime.add_days(d, days * (this.is_week() ? 7 : 1)));
	}

	refresh() {
		const date = this.date.get_value();
		if (!date) return;
		if (this.is_week()) {
			const facility = this.facility.get_value();
			if (!facility) {
				this.$body.html(`<div class="text-muted fa-empty">${__("Choose a facility to see its week.")}</div>`);
				return;
			}
			frappe.call(FA_API + "get_week", { facility, start_date: date }).then((r) => this.render_week(r.message));
			return;
		}
		frappe
			.call(FA_API + "get_availability", {
				date,
				facility_type: this.facility_type.get_value() || null,
				company: this.company.get_value() || null,
				location: this.location.get_value() || null,
			})
			.then((r) => this.render(r.message));
	}

	render(data) {
		this.data = data;
		const { facilities, bookings, start, end, slot_minutes: step } = data;
		this.$body.empty();
		$(`<div class="fa-day text-muted">${frappe.datetime.str_to_user(data.date)}(${this.weekday(data.date)})</div>`).appendTo(this.$body);
		if (!facilities.length) {
			$(`<div class="text-muted fa-empty">${__("No facilities match the filters.")}</div>`).appendTo(
				this.$body
			);
			return;
		}
		const slots = [];
		for (let m = start; m < end; m += step) slots.push(m);

		const by_facility = {};
		bookings.forEach((b) => (by_facility[b.facility] = by_facility[b.facility] || []).push(b));

		let html = this.grid_head(slots, step);
		facilities.forEach((f) => {
			html += `<tr><th class="fa-name">${this.facility_label(f)}</th>`;
			html += this.row_cells(f, by_facility[f.name] || [], slots, step);
			html += "</tr>";
		});
		html += "</tbody></table></div>" + this.legend();
		this.$body.append(html);
		this.bind_events();
	}

	grid_head(slots, step, first_col_label = "") {
		let html = `<div class="fa-scroll"><table class="fa-grid" style="width: ${200 + 38 * slots.length}px"><colgroup><col class="fa-col-name">`;
		slots.forEach(() => (html += '<col class="fa-col-slot">'));
		html += `</colgroup><thead><tr><th class="fa-name">${first_col_label}</th>`;
		slots.forEach((m) => {
			if (m % 60 === 0) html += `<th colspan="${60 / step}" class="fa-hour">${m / 60}</th>`;
		});
		return html + "</tr></thead><tbody>";
	}

	legend() {
		return `<div class="fa-legend text-muted">
			<span class="fa-swatch fa-approved"></span>${__("Approved", null, "Facility Booking")}
			<span class="fa-swatch fa-pending"></span>${__("Pending Approval", null, "Facility Booking")}
			<span class="fa-swatch fa-closed"></span>${__("Not available")}
			<span>${__("Click a free slot to book it.")}</span>
			<span>${__("＋ in a booked cell: more of this item are free")}</span></div>`;
	}

	render_week(data) {
		this.data = { facilities: [data.facility], bookings: [].concat(...data.days.map((d) => d.bookings.map((b) => ({ ...b, date: d.date })))) };
		const { facility: f, start, end, slot_minutes: step } = data;
		this.$body.empty();
		$(`<div class="fa-day">${this.facility_label(f)}</div>`).appendTo(this.$body);
		const slots = [];
		for (let m = start; m < end; m += step) slots.push(m);
		let html = this.grid_head(slots, step);
		data.days.forEach((d) => {
			const today = d.date === frappe.datetime.get_today() ? " fa-today" : "";
			html += `<tr><th class="fa-name${today}">${frappe.datetime.str_to_user(d.date)}(${this.weekday(d.date)})</th>`;
			html += this.row_cells(f, d.bookings, slots, step, d.date);
			html += "</tr>";
		});
		html += "</tbody></table></div>" + this.legend();
		this.$body.append(html);
		this.bind_events();
	}

	peak(bookings, from, to) {
		// Largest total quantity booked at any moment in [from, to).
		const ev = [];
		bookings.forEach((b) => {
			const s = Math.max(b.start, from), e = Math.min(b.end, to);
			if (s < e) ev.push([s, b.quantity || 1], [e, -(b.quantity || 1)]);
		});
		ev.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
		let cur = 0, peak = 0;
		ev.forEach(([, q]) => ((cur += q), (peak = Math.max(peak, cur))));
		return peak;
	}

	row_cells(facility, bookings, slots, step, date = null) {
		date = date || this.data.date;
		let html = "";
		let i = 0;
		while (i < slots.length) {
			const s = slots[i];
			const hit = (m) => bookings.filter((b) => b.start < m + step && b.end > m);
			let group = hit(s);
			if (group.length) {
				// Extend the cell while the next slot still touches a booking of this cell (or one chained to it).
				let j = i + 1;
				let group_end = Math.max(...group.map((b) => b.end));
				while (j < slots.length && slots[j] < group_end) {
					hit(slots[j]).forEach((b) => {
						if (!group.includes(b)) group.push(b);
					});
					group_end = Math.max(...group.map((b) => b.end));
					j++;
				}
				const pending = group.some((b) => b.status === "Pending Approval");
				const qty = facility.quantity || 1;
				const used = qty > 1 ? this.peak(group, slots[i], slots[i] + step) : qty;
				const more =
					qty > 1 && used < qty
						? `<a class="fa-more" data-facility="${encodeURIComponent(facility.name)}" data-minute="${slots[i]}" data-date="${date}" title="${__(
								"{0} of {1} booked",
								[used, qty]
						  )}">＋ ${used}/${qty}</a>`
						: qty > 1
						? `<span class="fa-count">${used}/${qty}</span>`
						: "";
				const items = group
					.map(
						(b) =>
							`<a class="fa-booking" data-name="${encodeURIComponent(b.name)}" title="${frappe.utils.escape_html(
								`${this.hhmm(b.start)}–${this.hhmm(b.end)} ${b.title} / ${b.booked_by_name} (${__(b.status, null, "Facility Booking")})`
							)}">${this.hhmm(b.start)} ${frappe.utils.escape_html(b.title)}${
								b.is_mine ? " ★" : ""
							}</a>`
					)
					.join("");
				html += `<td colspan="${j - i}" class="fa-cell ${pending ? "fa-pending" : "fa-approved"}">${more}${items}</td>`;
				i = j;
			} else if (s < facility.open_from || s + step > facility.open_to) {
				html += '<td class="fa-cell fa-closed"></td>';
				i++;
			} else {
				html += `<td class="fa-cell fa-free" data-facility="${encodeURIComponent(
					facility.name
				)}" data-minute="${s}" data-date="${date}" title="${this.hhmm(s)}"></td>`;
				i++;
			}
		}
		return html;
	}

	bind_events() {
		this.$body.find(".fa-booking").on("click", (e) => {
			e.stopPropagation();
			frappe.set_route("Form", "Facility Booking", decodeURIComponent($(e.currentTarget).attr("data-name")));
		});
		this.$body.find(".fa-free, .fa-more").on("click", (e) => {
			e.stopPropagation();
			const $td = $(e.currentTarget);
			this.new_booking(decodeURIComponent($td.attr("data-facility")), cint($td.attr("data-minute")), $td.attr("data-date"));
		});
	}

	new_booking(facility_name, minute, date) {
		// One hour by default, shortened by the next booking (of a single item) or the closing time.
		const f = this.data.facilities.find((x) => x.name === facility_name);
		date = date || this.data.date;
		const next =
			(f.quantity || 1) > 1
				? 24 * 60
				: this.data.bookings
						.filter((b) => b.facility === facility_name && b.start > minute && (!b.date || b.date === date))
						.reduce((m, b) => Math.min(m, b.start), 24 * 60);
		const to = Math.min(minute + 60, next, f.open_to);
		frappe.new_doc("Facility Booking", {
			facility: facility_name,
			from_datetime: `${date} ${this.hhmm(minute)}:00`,
			to_datetime: to >= 24 * 60 ? `${frappe.datetime.add_days(date, 1)} 00:00:00` : `${date} ${this.hhmm(to)}:00`,
		});
	}

	facility_label(f) {
		const meta = [
			__(f.facility_type || ""),
			f.location,
			f.capacity ? __("{0} people", [f.capacity]) : "",
			(f.quantity || 1) > 1 ? __("{0} units", [f.quantity]) : "",
		]
			.filter(Boolean)
			.join(" / ");
		const hours = f.available_from || f.available_to ? `${f.available_from || ""}–${f.available_to || ""}` : "";
		return `<a href="/app/facility/${encodeURIComponent(f.name)}">${frappe.utils.escape_html(f.name)}</a>${
			f.requires_approval ? ` <span class="text-muted" title="${__("Requires Approval")}">${__("(approval)")}</span>` : ""
		}<div class="text-muted small">${frappe.utils.escape_html(meta)}${hours ? " " + hours : ""}</div>`;
	}

	hhmm(m) {
		return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
	}

	weekday(date) {
		// The browser's short weekday in the user's language (月, 火 … in Japanese).
		return frappe.datetime.str_to_obj(date).toLocaleDateString(frappe.boot.lang || "en", { weekday: "short" });
	}

	add_style() {
		if (document.getElementById("facility-availability-style")) return;
		$(`<style id="facility-availability-style">
			.facility-availability { padding: var(--padding-md); }
			.fa-day { margin-bottom: var(--margin-sm); }
			.fa-empty { padding: var(--padding-lg) 0; }
			.fa-scroll { overflow-x: auto; }
			.fa-grid { border-collapse: collapse; table-layout: fixed; }
			.fa-col-name { width: 200px; }
			.fa-col-slot { width: 38px; }
			.fa-grid th, .fa-grid td { border: 1px solid var(--border-color); }
			.fa-grid .fa-hour { font-weight: normal; font-size: var(--text-xs); color: var(--text-muted); padding: 2px 4px; text-align: left; }
			.fa-grid .fa-name { position: sticky; left: 0; z-index: 1; background: var(--card-bg); padding: 6px 8px; font-weight: normal; vertical-align: top; text-align: left; }
			.fa-cell { height: 44px; overflow: hidden; padding: 2px 4px; vertical-align: top; font-size: var(--text-xs); }
			.fa-free { cursor: pointer; }
			.fa-free:hover { background: var(--control-bg); }
			.fa-closed { background: var(--subtle-fg); }
			.fa-approved { background: var(--green-100); }
			.fa-pending { background: var(--yellow-100); }
			.fa-more { display: block; font-size: var(--text-xs); color: var(--text-muted); cursor: pointer; }
			.fa-count { display: block; font-size: var(--text-xs); color: var(--text-muted); }
			.fa-today { font-weight: bold !important; }
			.fa-booking { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; line-height: 1.3; color: var(--text-color); cursor: pointer; }
			.fa-legend { margin-top: var(--margin-sm); font-size: var(--text-xs); display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
			.fa-swatch { display: inline-block; width: 14px; height: 14px; border: 1px solid var(--border-color); margin-right: 4px; vertical-align: middle; }
		</style>`).appendTo("head");
	}
}
