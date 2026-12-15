# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""AI agent skills for japan_workplace (/approve, /ringi-apply, /facility-book, /schedule-meeting,
/bulletin-draft, /find-person).

Skills normally reach a tenant from Press (catalog mirror). Until this package is published on Press, `register`
writes the same three rows the mirror writes — AI Skill Package, AI Skill, AI Package Entitlement — on the site:

    bench --site <site> execute japan_workplace.ai_skills.register
    bench --site <site> execute japan_workplace.ai_skills.unregister

Those that submit documents are finalizing to ai_agent_app: they run only when the user types the /command, and every
submit asks the user to confirm. /find-person only reads, so the agent may also pick it by itself. They do nothing on a site without ai_agent_app.
"""

from pathlib import Path

import frappe

PACKAGE = "lifegence-workplace"
VERSION = "0.6.0"
SOURCE = "japan_workplace"
SKILLS = {
	"approve": {
		"title": "Approve",
		"title_ja": "承認",
		"allowed_tools": "run_report,query_frappe_doc,search_frappe_docs,create_frappe_doc,submit_document",
	},
	"ringi-apply": {
		"title": "Apply a ringi",
		"title_ja": "稟議申請",
		"allowed_tools": "search_frappe_docs,query_frappe_doc,run_report,create_frappe_doc,submit_document",
	},
	"facility-book": {
		"title": "Book a facility",
		"title_ja": "施設予約",
		"allowed_tools": "search_frappe_docs,query_frappe_doc,create_frappe_doc,submit_document",
	},
	"schedule-meeting": {
		"title": "Schedules and meetings",
		"title_ja": "予定の確認・会議の調整",
		"allowed_tools": "run_report,create_frappe_doc,submit_document",
	},
	"bulletin-draft": {
		"title": "Bulletin board",
		"title_ja": "掲示の検索・下書き",
		"allowed_tools": "search_frappe_docs,query_frappe_doc,create_frappe_doc",
	},
	"find-person": {"title": "Find a person", "title_ja": "社員名簿", "allowed_tools": "run_report", "risk": "read"},
}


def skill_md(command):
	return (Path(__file__).parent / command / "SKILL.md").read_text(encoding="utf-8")


def description_of(md):
	for line in md.splitlines():
		if line.startswith("description:"):
			return line.split(":", 1)[1].strip()
	return ""


def _require_agent_app():
	if "ai_agent_app" not in frappe.get_installed_apps():
		frappe.throw("ai_agent_app is not installed on this site")


def register():
	_require_agent_app()
	from ai_agent_app.desk_lock import CATALOG, allow

	# A published version cannot be changed, so a new version of this package replaces the old one.
	if frappe.db.get_value("AI Skill Package", PACKAGE, "version") not in (None, VERSION):
		unregister()

	with allow(CATALOG):
		pkg = frappe.db.exists("AI Skill Package", PACKAGE) and frappe.get_doc("AI Skill Package", PACKAGE)
		if not pkg:
			pkg = frappe.new_doc("AI Skill Package")
			pkg.package_id = PACKAGE
		pkg.update(
			{
				"title": "Lifegence Workplace",
				"title_ja": "ワークプレイス（稟議・施設予約・予定・掲示板・社員名簿）",
				"category": "Vertical",
				"version": VERSION,
				"current_version": VERSION,
				"publisher": "Lifegence",
				"description": "Ringi approval, facility booking, scheduling, the bulletin board and the employee directory through the AI agent (japan_workplace).",
			}
		)
		pkg.flags.ignore_permissions = True
		pkg.save()
		pkg.db_set("workflow_state", "Published", update_modified=False)

		for command, meta in SKILLS.items():
			md = skill_md(command)
			name = frappe.db.get_value("AI Skill", {"package": PACKAGE, "command": command})
			doc = frappe.get_doc("AI Skill", name) if name else frappe.new_doc("AI Skill")
			doc.update(
				{
					"package": PACKAGE,
					"command": command,
					"title": meta["title"],
					"title_ja": meta["title_ja"],
					"description": description_of(md),
					"allowed_tools": meta["allowed_tools"],
					"skill_md": md,
					"body": "",
					"lifegence_risk_class": meta.get("risk", "finalizing"),
					# Not 1: that would stop the agent for a confirmation on every tool, searches included. Creating
					# and submitting a document ask the user to confirm anyway, because of the risk of those tools.
					"approval_required": 0,
					"enabled": 1,
				}
			)
			doc.flags.ignore_permissions = True
			doc.save()

		filters = {"tenant_id": frappe.local.site, "package": PACKAGE}
		name = frappe.db.get_value("AI Package Entitlement", filters)
		ent = frappe.get_doc("AI Package Entitlement", name) if name else frappe.new_doc("AI Package Entitlement")
		ent.update({**filters, "status": "Active", "valid_from": frappe.utils.today(), "sync_source": SOURCE})
		ent.flags.ignore_permissions = True
		ent.save()
	frappe.db.commit()
	_invalidate()
	print(f"registered {PACKAGE} {VERSION}: {', '.join('/' + c for c in SKILLS)} for {frappe.local.site}")


def unregister():
	_require_agent_app()
	from ai_agent_app.desk_lock import CATALOG, allow

	with allow(CATALOG):
		for name in frappe.get_all("AI Package Entitlement", filters={"package": PACKAGE}, pluck="name"):
			frappe.delete_doc("AI Package Entitlement", name, ignore_permissions=True, force=True)
		for name in frappe.get_all("AI Skill", filters={"package": PACKAGE}, pluck="name"):
			frappe.delete_doc("AI Skill", name, ignore_permissions=True, force=True)
		if frappe.db.exists("AI Skill Package", PACKAGE):
			frappe.delete_doc("AI Skill Package", PACKAGE, ignore_permissions=True, force=True)
	frappe.db.commit()
	_invalidate()
	print(f"unregistered {PACKAGE}")


def _invalidate():
	try:
		from ai_agent_app import entitlement

		entitlement.invalidate()
	except Exception:
		pass
