app_name = "japan_workplace"
app_title = "Japan Workplace"
app_publisher = "Lifegence Corporation"
app_description = "Japanese workplace practices on Frappe: facility booking, ringi approval, circulation, bulletin board, group schedule"
app_email = "contact@lifegence.com"
app_license = "GPL-3.0-or-later"

# Apps
# ------------------

required_apps = ["frappe/erpnext"]

app_logo_url = "/assets/japan_workplace/images/logo.svg"
app_home = "/desk/japan-workplace"

add_to_apps_screen = [
	{
		"name": app_name,
		"logo": app_logo_url,
		"title": app_title,
		# Also the first page after logging in, where System Settings > Default App is this app.
		"route": "/desk/workplace-home",
		"has_permission": "japan_workplace.rights.has_app_permission",
	}
]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "japan_workplace",
# 		"logo": "/assets/japan_workplace/logo.png",
# 		"title": "Japan Workplace",
# 		"route": "/japan_workplace",
# 		"has_permission": "japan_workplace.api.permission.has_app_permission",
# 	}
# ]

# The dock, the rail down the left of the desk, is a document rather than a hook. Author it in
# Manage Dock on a developer-mode site and press Export to App, and it is written to
# `japan_workplace/dock/japan_workplace/japan_workplace.json` for git to carry. An app that ships none has no
# rail: its sidebar gets a switcher in the header instead.
#
# A companion app, one that extends a host app rather than standing on its own, says so with
# `mount_on` on that same record, and its entries are appended to the host's rail. Mounting keeps
# the companion off the apps screen, so it takes precedence over any add_to_apps_screen above.

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/japan_workplace/css/japan_workplace.css"
# app_include_js = "/assets/japan_workplace/js/japan_workplace.js"

# include js, css files in header of web template
# web_include_css = "/assets/japan_workplace/css/japan_workplace.css"
# web_include_js = "/assets/japan_workplace/js/japan_workplace.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "japan_workplace/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_kanban_js = {"doctype" : "public/js/doctype_kanban.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "japan_workplace/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "japan_workplace.utils.jinja_methods",
# 	"filters": "japan_workplace.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "japan_workplace.install.before_install"
# after_install = "japan_workplace.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "japan_workplace.uninstall.before_uninstall"
# after_uninstall = "japan_workplace.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "japan_workplace.utils.before_app_install"
# after_app_install = "japan_workplace.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "japan_workplace.utils.before_app_uninstall"
# after_app_uninstall = "japan_workplace.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "japan_workplace.build.after_build"

# To hook into the build process of other apps
# The list of apps being built is passed as an argument

# after_app_build = "japan_workplace.build.after_app_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "japan_workplace.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["japan_workplace.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"japan_workplace.tasks.all"
# 	],
# 	"daily": [
# 		"japan_workplace.tasks.daily"
# 	],
# 	"hourly": [
# 		"japan_workplace.tasks.hourly"
# 	],
# 	"weekly": [
# 		"japan_workplace.tasks.weekly"
# 	],
# 	"monthly": [
# 		"japan_workplace.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "japan_workplace.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "japan_workplace.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "japan_workplace.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "japan_workplace.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# A personal page must not keep a user, a number card or a DocType from being deleted.
ignore_links_on_delete = ["Workplace Personal Page"]

# Request Events
# ----------------
# before_request = ["japan_workplace.utils.before_request"]
# after_request = ["japan_workplace.utils.after_request"]

# Job Events
# ----------
# before_job = ["japan_workplace.utils.before_job"]
# after_job = ["japan_workplace.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"japan_workplace.auth.validate"
# ]

# on_social_login = "japan_workplace.auth.on_social_login"

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []


# Japan Workplace ------------------------------------------------------------
calendars = ["Facility Booking"]

# Ringi: approvers read the ringi they are on; everyone else sees only their own.
has_permission = {
	"Facility": "japan_workplace.facility_booking.access.facility_has_permission",
	"Facility Booking": "japan_workplace.facility_booking.access.booking_has_permission",
	"Ringi": "japan_workplace.ringi.doctype.ringi.ringi.has_permission",
	"Phone Message": "japan_workplace.workplace_portal.doctype.phone_message.phone_message.has_permission",
	"Circulation": "japan_workplace.circulation.doctype.circulation.circulation.has_permission",
	"Approval Action": "japan_workplace.ringi.doctype.approval_action.approval_action.has_permission",
	"Schedule Group": "japan_workplace.schedule.doctype.schedule_group.schedule_group.has_permission",
	"Bulletin Post": "japan_workplace.bulletin.audience.has_permission",
	"LINE Connect Link": "japan_workplace.line_connect.webhook.own_permission",
	"LINE Receipt": "japan_workplace.line_connect.webhook.own_permission",
}
permission_query_conditions = {
	"Facility": "japan_workplace.facility_booking.access.facility_query_conditions",
	"Facility Booking": "japan_workplace.facility_booking.access.booking_query_conditions",
	"Ringi": "japan_workplace.ringi.doctype.ringi.ringi.get_permission_query_conditions",
	"Phone Message": "japan_workplace.workplace_portal.doctype.phone_message.phone_message.get_permission_query_conditions",
	"Circulation": "japan_workplace.circulation.doctype.circulation.circulation.get_permission_query_conditions",
	"Approval Action": "japan_workplace.ringi.doctype.approval_action.approval_action.get_permission_query_conditions",
	"Schedule Group": "japan_workplace.schedule.doctype.schedule_group.schedule_group.get_permission_query_conditions",
	"Bulletin Post": "japan_workplace.bulletin.audience.get_permission_query_conditions",
	"LINE Connect Link": "japan_workplace.line_connect.webhook.link_query",
	"LINE Receipt": "japan_workplace.line_connect.webhook.receipt_query",
	"File": "japan_workplace.bulletin.audience.file_query_conditions",
	"Comment": "japan_workplace.bulletin.audience.comment_query_conditions",
}

scheduler_events = {
	"daily": ["japan_workplace.circulation.doctype.circulation.circulation.remind_due"],
	"cron": {"*/5 * * * *": ["japan_workplace.bulletin.delivery.run_schedule"]},
}

# Ringi Requirement: documents that need a decided ringi before submit, and the "Create Ringi" button on their forms.
doc_events = {
	"*": {"before_submit": "japan_workplace.ringi.requirement.check_on_submit"},
	"User": {"on_trash": "japan_workplace.workplace_portal.personal.on_user_deleted"},
	"Event": {
		"validate": "japan_workplace.schedule.participants.validate",
		"on_update": "japan_workplace.schedule.participants.on_update",
	},
	"File": {"validate": "japan_workplace.bulletin.audience.validate_file"},
	"Comment": {"validate": "japan_workplace.bulletin.audience.validate_comment"},
}
boot_session = "japan_workplace.ringi.requirement.boot_session"
app_include_js = "japan_workplace.bundle.js"
after_install = "japan_workplace.setup.after_migrate"
# Not setup_wizard_complete: an app with that hook makes Frappe ask for the setup again on sites that finished it.
setup_wizard_success = "japan_workplace.setup.translate_first_categories"

# Japanese names with the family name first
extend_doctype_class = {
	"Employee": "japan_workplace.person_name.EmployeeName",
	"User": "japan_workplace.person_name.UserName",
}
before_request = ["japan_workplace.person_name.use_stored_names"]
before_job = ["japan_workplace.person_name.use_stored_names"]
before_migrate = "japan_workplace.setup.before_migrate"
after_migrate = "japan_workplace.setup.after_migrate"

# The date seal and the answers of a ringi form, for the print format of a ringi
jinja = {"methods": ["japan_workplace.ringi.seal.date_seal", "japan_workplace.ringi.form.display"]}
