"""Prepare a fresh CI site: the tests need a company, as on any site after the setup wizard.

Run with ``bench --site <site> execute japan_workplace.tests.ci_setup.setup``.
"""

import frappe
from frappe.utils import now_datetime


def setup():
	if frappe.get_all("Company", limit=1):
		return
	from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

	year = now_datetime().year
	setup_complete(
		{
			"language": "English",
			"country": "Japan",
			"timezone": "Asia/Tokyo",
			"currency": "JPY",
			"full_name": "CI Administrator",
			"email": "ci-admin@example.com",
			# The setup wizard checks the password against the password policy.
			"password": "Ci-Setup-" + frappe.generate_hash(length=16),
			"company_name": "_Test Company",
			"company_abbr": "_TC",
			"chart_of_accounts": "Standard",
			"fy_start_date": f"{year}-01-01",
			"fy_end_date": f"{year}-12-31",
		}
	)
	frappe.db.commit()
