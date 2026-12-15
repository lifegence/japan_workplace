// Copyright (c) 2026, Lifegence Corporation
// License: GNU General Public License v3. See license.txt

const CIRC_API = "japan_workplace.circulation.doctype.circulation.circulation.";

frappe.ui.form.on("Circulation", {
	refresh(frm) {
		const survey = (frm.doc.questions || []).length > 0;
		const onload = frm.doc.__onload || {};
		if (frm.doc.docstatus === 1) {
			const counts = [frm.doc.read_count || 0, frm.doc.recipient_count || 0];
			frm.dashboard.add_comment(survey ? __("{0} of {1} have answered", counts) : __("{0} of {1} have read it", counts), "blue", true);
			if (survey && onload.is_sender) frm.add_custom_button(__("Results"), () => circ_results(frm));
			if (onload.is_sender && frm.doc.status === "Circulating" && frm.doc.read_count < frm.doc.recipient_count) {
				frm.add_custom_button(__("Remind Those Not Done"), () =>
					frappe.confirm(__("Remind everyone who has not answered or read it yet?"), () =>
						frappe.call(CIRC_API + "remind", { name: frm.doc.name }).then((r) => {
							frappe.show_alert({ message: __("Reminded {0} people", [r.message]), indicator: "green" });
							frm.reload_doc();
						})
					)
				);
			}
		}
		if (frm.doc.docstatus === 1 && !(frm.doc.__onload && frm.doc.__onload.may_cancel)) {
			frm.page.clear_secondary_action(); // Cancel: the sender's, refused by the server for everyone else
		}
		if (survey && onload.my_unread) {
			frm.page.set_primary_action(__("Answer the Survey"), () => circ_answer(frm));
			return circ_add_recipients_button(frm);
		}
		if (frm.doc.__onload && frm.doc.__onload.my_unread) {
			frm.page.set_primary_action(__("Confirm Read"), () =>
				frappe.prompt(
					{ fieldname: "comment", fieldtype: "Small Text", label: __("Comment") },
					(v) => frappe.call(CIRC_API + "confirm_read", { name: frm.doc.name, comment: v.comment }).then(() => frm.reload_doc()),
					__("Confirm Read"),
					__("Confirm Read")
				)
			);
		}
		circ_add_recipients_button(frm);
	},
	add_role(frm) {
		frm.doc.add_role && frm.save();
	},
	add_department(frm) {
		frm.doc.add_department && frm.save();
	},
});

function circ_add_recipients_button(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.status === "Circulating" && frm.doc.sender === frappe.session.user) {
			frm.add_custom_button(__("Add Recipients"), () => {
				const d = new frappe.ui.Dialog({
					title: __("Add Recipients"),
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
					primary_action(v) {
						d.hide();
						frappe.call(CIRC_API + "add_recipients", { name: frm.doc.name, users: v.users }).then(() => frm.reload_doc());
					},
				});
				d.show();
			});
		}
}

function circ_answer(frm) {
	const fields = [];
	(frm.doc.questions || []).forEach((q) => {
		const choices = (q.choices || "").split("\n").filter(Boolean);
		const base = { fieldname: `q${q.idx}`, label: `${q.idx}. ${q.question}`, reqd: q.required ? 1 : 0 };
		if (q.answer_type === "Single Choice") fields.push({ ...base, fieldtype: "Select", options: ["", ...choices] });
		else if (q.answer_type === "Multiple Choice")
			fields.push({ ...base, fieldtype: "MultiCheck", options: choices.map((c) => ({ label: c, value: c })), columns: 1, sort_options: false });
		else fields.push({ ...base, fieldtype: "Small Text" });
	});
	fields.push({ fieldname: "comment", fieldtype: "Small Text", label: __("Comment") });
	const d = new frappe.ui.Dialog({
		title: __("Answer the Survey"),
		fields,
		primary_action_label: __("Send the Answers"),
		primary_action(v) {
			const answers = {};
			(frm.doc.questions || []).forEach((q) => {
				answers[q.idx] = q.answer_type === "Multiple Choice" ? d.fields_dict[`q${q.idx}`].get_checked_options() : v[`q${q.idx}`] || null;
				if (q.required && q.answer_type === "Multiple Choice" && !answers[q.idx].length) {
					frappe.throw(__("Question {0} needs an answer", [q.idx]));
				}
			});
			frappe.call(CIRC_API + "confirm_read", { name: frm.doc.name, comment: v.comment, answers }).then(() => {
				d.hide();
				frappe.show_alert({ message: __("Thank you for answering"), indicator: "green" });
				frm.reload_doc();
			});
		},
	});
	d.show();
}

function circ_results(frm) {
	frappe.call(CIRC_API + "get_results", { name: frm.doc.name }).then((r) => {
		const res = r.message;
		const esc = frappe.utils.escape_html;
		const body = res.questions
			.map((q) => {
				let inner;
				if (q.texts) {
					inner = q.texts.length
						? `<ul>${q.texts.map((t) => `<li>${esc(t.text)}${t.by ? ` <span class="text-muted small">${esc(t.by)}</span>` : ""}</li>`).join("")}</ul>`
						: `<div class="text-muted">${__("No answers yet")}</div>`;
				} else {
					const max = Math.max(1, ...q.counts.map((c) => c.count));
					inner = `<table class="table table-sm circ-results">${q.counts
						.map(
							(c) => `<tr><td style="width:35%">${esc(c.choice)}</td><td style="width:45%"><div class="circ-bar" style="width:${(100 * c.count) / max}%"></div></td>
								<td class="text-right">${__("{0} people", [c.count])}</td></tr>${
									q.by_choice && q.by_choice[c.choice].length
										? `<tr><td></td><td colspan="2" class="text-muted small">${q.by_choice[c.choice].map(esc).join("、")}</td></tr>`
										: ""
								}`
						)
						.join("")}</table>`;
				}
				return `<h5>${q.idx}. ${esc(q.question)}</h5>${inner}`;
			})
			.join("");
		const head = `<p>${__("{0} of {1} have answered", [res.answered, res.recipients])}${res.anonymous ? `　${__("(anonymous)")}` : ""}</p>${
			res.unanswered.length ? `<p class="text-muted small">${__("Not answered yet")}: ${res.unanswered.map(esc).join("、")}</p>` : ""
		}`;
		const d = new frappe.ui.Dialog({
			title: __("Results"),
			size: "large",
			fields: [{ fieldtype: "HTML", fieldname: "body", options: `<style>.circ-bar{height:10px;background:var(--primary);border-radius:3px;min-width:2px}</style>${head}${body}` }],
			primary_action_label: __("Download CSV"),
			primary_action() {
				const rows = [[__("Question"), __("Choice / Answer"), __("Count / Answered By")]];
				res.questions.forEach((q) => {
					if (q.texts) q.texts.forEach((t) => rows.push([q.question, t.text, t.by || ""]));
					else q.counts.forEach((c) => rows.push([q.question, c.choice, c.count]));
				});
				frappe.tools.downloadify(rows, null, `${frm.doc.name}_results`);
			},
		});
		d.show();
	});
}
