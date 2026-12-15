# Copyright (c) 2026, Lifegence Corporation
# License: GNU General Public License v3. See license.txt

"""The form of a ringi set by its type (fields, line items, documents to attach) and the date seal of the print."""

import frappe
from frappe.tests import IntegrationTestCase

from japan_workplace.ringi import seal
from japan_workplace.ringi.doctype.ringi import test_ringi as tr
from japan_workplace.ringi.doctype.ringi.ringi import apply, approve, build_route

FORM = "RG Form Purchase"


def make_type(**kw):
	if frappe.db.exists("Ringi Type", FORM):
		frappe.delete_doc("Ringi Type", FORM, force=True)
	return frappe.get_doc(
		{
			"doctype": "Ringi Type",
			"type_name": FORM,
			"fields": [
				{"label": "Vendor", "fieldtype": "Data", "reqd": 1},
				{"label": "Delivery", "fieldtype": "Date"},
				{"label": "Budget", "fieldtype": "Select", "options": "Within budget\nOver budget", "reqd": 1},
				{"label": "Quantity", "fieldtype": "Number"},
			],
			"use_items": 1,
			"attachments": [{"label": "Quotation", "required": 1}, {"label": "Catalogue", "required": 0}],
			**kw,
		}
	).insert()


def attach(doc, label):
	f = frappe.get_doc({"doctype": "File", "file_name": f"{label}.txt", "content": b"x", "attached_to_doctype": "Ringi",
		"attached_to_name": doc.name, "is_private": 1}).insert(ignore_permissions=True)
	next(a for a in doc.attachments if a.label == label).file = f.file_url


def values(doc, **answers):
	for r in doc.values:
		if r.label in answers:
			r.value = answers[r.label]


class TestRingiForm(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		tr.setup_fixtures()
		make_type()
		tr.make_template("RG Form", [{"step_no": 1, "step_type": "Decision", "approver_source": "Superior", "level": 1}], ringi_type=FORM)
		frappe.db.commit()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def new(self):
		r = tr.new_ringi(0, ringi_type=FORM, title="Chairs")
		return frappe.get_doc("Ringi", r.name)

	def save(self, doc):
		return tr.as_user(tr.APPLICANT, doc.save)

	def test_the_form_follows_the_type(self):
		r = self.new()
		self.assertEqual([v.label for v in r.values], ["Vendor", "Delivery", "Budget", "Quantity"])
		self.assertEqual([(a.label, a.required) for a in r.attachments], [("Quotation", 1), ("Catalogue", 0)])
		self.assertTrue(r.use_items)
		# What was filled in stays when the type changes, as long as the question is still asked
		values(r, Vendor="ACME")
		self.save(r)
		frappe.db.set_value("Ringi Type Field", {"parent": FORM, "label": "Quantity"}, "label", "Pieces")
		frappe.clear_document_cache("Ringi Type", FORM)
		r.reload()
		self.save(r)
		self.assertEqual([(v.label, v.value) for v in r.values][0], ("Vendor", "ACME"))
		self.assertIn("Pieces", [v.label for v in r.values])

	def test_answers_are_checked(self):
		r = self.new()
		for label, bad in (("Delivery", "not a date"), ("Budget", "Maybe"), ("Quantity", "twelve")):
			r.reload()
			values(r, **{label: bad})
			self.assertRaises(frappe.ValidationError, self.save, r)
		r.reload()
		values(r, Delivery="2027-01-15", Budget="Over budget", Quantity="1,200")
		self.save(r)
		self.assertEqual({v.label: v.value for v in r.values}["Quantity"], "1200")

	def test_line_items_make_the_amount(self):
		r = self.new()
		r.append("items", {"item_name": "Chair", "qty": 4, "rate": 12000})
		r.append("items", {"item_name": "Desk", "qty": 1, "rate": 50000})
		self.save(r)
		self.assertEqual([i.amount for i in r.items], [48000, 50000])
		self.assertEqual(r.amount, 98000)
		r.items[0].rate = -1
		self.assertRaises(frappe.ValidationError, self.save, r)

	def test_apply_needs_what_is_required_and_then_it_is_kept(self):
		r = self.new()
		build = lambda: tr.as_user(tr.APPLICANT, apply, r.name)  # noqa: E731
		with self.assertRaises(frappe.ValidationError) as e:
			build()
		for missing in ("Vendor", "Budget", "Quotation", "Line Items"):
			self.assertIn(missing, str(e.exception))
		values(r, Vendor="ACME", Budget="Within budget")
		r.append("items", {"item_name": "Chair", "qty": 2, "rate": 10000})
		attach(r, "Quotation")
		self.save(r)
		build()
		self.assertEqual(tr.status_of(r.name), "In Approval")
		# After applying, the answers, the items and the documents are the record of what was applied for
		r.reload()
		values(r, Vendor="Someone else")
		self.assertRaises(frappe.ValidationError, self.save, r)
		r.reload()
		r.items[0].qty = 3
		self.assertRaises(frappe.ValidationError, self.save, r)

	def test_type_of_another_company(self):
		companies = frappe.get_all("Company", pluck="name", limit=2)
		if len(companies) < 2:
			self.skipTest("needs two companies")
		frappe.db.set_value("Ringi Type", FORM, "company", companies[0])
		frappe.clear_document_cache("Ringi Type", FORM)
		doc = frappe.get_doc({"doctype": "Ringi", "title": "Other", "ringi_type": FORM, "company": companies[1]})
		self.assertRaises(frappe.ValidationError, tr.as_user, tr.APPLICANT, doc.insert)

	def test_date_seal_and_print(self):
		svg = seal.date_seal(tr.MANAGER, "2026-12-13", name="<b>Rg</b> manager")
		self.assertIn("26.12.13", svg)
		self.assertIn("<svg", svg)
		self.assertNotIn("<b>", svg)  # the name is escaped
		frappe.db.set_value("User", tr.MANAGER, "last_name", "鈴木")
		frappe.clear_document_cache("User", tr.MANAGER)
		self.assertIn("鈴木", seal.date_seal(tr.MANAGER, "2026-12-13"))
		# The print of a decided ringi carries the seal of who decided
		r = self.new()
		values(r, Vendor="ACME", Budget="Within budget")
		r.append("items", {"item_name": "Chair", "qty": 2, "rate": 10000})
		attach(r, "Quotation")
		self.save(r)
		tr.as_user(tr.APPLICANT, build_route, r.name)
		tr.as_user(tr.APPLICANT, apply, r.name)
		tr.as_user(tr.MANAGER, approve, r.name)
		self.assertEqual(tr.status_of(r.name), "Decided")
		html = frappe.get_print("Ringi", r.name, "Ringi Document")
		self.assertIn("date-seal", html)
		self.assertIn("ACME", html)
		self.assertIn("Chair", html)
		self.assertIn("Quotation", html)
