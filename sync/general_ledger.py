"""Send a customer's General Ledger as a PDF on WhatsApp.

Used by the "WhatsApp Send" button on the General Ledger report
(public/js/general_ledger.js). Needs Party Type = Customer and exactly one
Customer selected. Template: "customer_ledger" by default, or the template of an
enabled Configuration row with Template Doctype = "GL Entry". URL / API key come
from Configuration, like the other WhatsApp sends.

Suggested template (Utility, header = Document), 4 parameters:
    Dear {{1}}, please find attached your account statement from {{2}} to {{3}}.
    Closing balance: {{4}}.
"""

import json

import frappe
import requests
from frappe import _
from frappe.utils import fmt_money, formatdate
from frappe.utils.pdf import get_pdf

from sync.whatsapp import get_whatsapp_credentials

TEMPLATE_DOCTYPE = "GL Entry"
# Used when Configuration has no "GL Entry" row; a row's template name overrides it.
DEFAULT_TEMPLATE = "customer_ledger"
# Same layout as the General Ledger report's own Print / PDF.
LEDGER_TEMPLATE = "sync/templates/general_ledger_whatsapp.html"


@frappe.whitelist()
def send_ledger_whatsapp(filters):
	filters = frappe._dict(json.loads(filters) if isinstance(filters, str) else filters)

	if filters.party_type != "Customer":
		frappe.throw(_("Set Party Type to Customer to send the ledger on WhatsApp."))
	party = filters.party or []
	if isinstance(party, str):
		party = [party]
	if len(party) != 1:
		frappe.throw(_("Select exactly one Customer to send the ledger on WhatsApp."))
	customer = party[0]

	if not frappe.get_doc("Report", "General Ledger").is_permitted():
		frappe.throw(_("You are not permitted to view the General Ledger."), frappe.PermissionError)
	frappe.has_permission("Customer", "read", customer, throw=True)

	mobile = get_customer_mobile(customer)
	if not mobile:
		frappe.throw(
			_("Mobile number is missing for Customer {0}. Please add it on the Customer or its primary Contact.").format(
				frappe.bold(customer)
			)
		)

	credentials = get_ledger_credentials()

	customer_name = frappe.db.get_value("Customer", customer, "customer_name") or customer
	filters.party = [customer]
	filters.party_name = [customer_name]
	html, closing = build_ledger_html(filters)
	pdf_content = get_pdf(html)

	file_name = f"Ledger-{customer}-{filters.from_date}-to-{filters.to_date}.pdf".replace("/", "-")
	file_doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": file_name,
			"attached_to_doctype": "Customer",
			"attached_to_name": customer,
			"is_private": 1,
			"content": pdf_content,
		}
	).insert(ignore_permissions=True)

	payload = {
		"receiverMobileNo": mobile,
		"templateName": credentials["template_name"],
		"language": credentials["language"],
		"param1": customer_name,
		"param2": formatdate(filters.from_date),
		"param3": formatdate(filters.to_date),
		"param4": fmt_money(closing, currency=filters.presentation_currency),
	}

	try:
		response = requests.post(
			credentials["url"],
			headers={"x-api-key": credentials["api_key"]},
			data=payload,
			files={"UploadFile": (file_name, pdf_content, "application/pdf")},
			timeout=60,
		)
		text = (response.text or "").strip()
		ok = response.ok and not text.upper().startswith("ERROR")
	except Exception as e:
		frappe.log_error(title="General Ledger WhatsApp Error", message=frappe.get_traceback())
		text, ok = str(e), False

	log_status(customer, mobile, file_doc.file_url, "Sent" if ok else "Failed", text)
	if not ok:
		frappe.throw(_("WhatsApp send failed: {0}").format(text[:300]))
	return {"status": "Sent", "mobile": mobile}


def get_ledger_credentials():
	"""URL and API key from Configuration; template from its "GL Entry" row, else customer_ledger."""
	from sync.whatsapp import WHATSAPP_API_URL, WHATSAPP_LANGUAGE

	config = frappe.get_single("Configuration")
	row = next((r for r in config.configuration_details if r.template_doctype == TEMPLATE_DOCTYPE), None)
	if row and not row.enable:
		frappe.throw(_('WhatsApp ledger sending is disabled in Configuration (row "{0}").').format(TEMPLATE_DOCTYPE))
	if row:
		return get_whatsapp_credentials(TEMPLATE_DOCTYPE)

	api_key = config.get_password("api_key", raise_exception=False)
	if not api_key:
		frappe.throw(_("WhatsApp API Key is missing in Configuration."))
	return {
		"api_key": api_key,
		"template_name": DEFAULT_TEMPLATE,
		"language": WHATSAPP_LANGUAGE,
		"url": config.url or WHATSAPP_API_URL,
	}


def get_customer_mobile(customer):
	"""Customer's mobile, else its primary Contact's, else any linked Contact's."""
	mobile = frappe.db.get_value("Customer", customer, "mobile_no")
	if not mobile:
		contacts = frappe.db.sql(
			"""select c.mobile_no from `tabContact` c
			join `tabDynamic Link` dl on dl.parent = c.name and dl.parenttype = 'Contact'
			where dl.link_doctype = 'Customer' and dl.link_name = %s and ifnull(c.mobile_no, '') != ''
			order by c.is_primary_contact desc, c.modified desc limit 1""",
			customer,
		)
		mobile = contacts[0][0] if contacts else None
	return "".join(ch for ch in (mobile or "") if ch.isdigit()) or None


def build_ledger_html(filters):
	"""Ledger HTML (General Ledger report print layout) and closing balance."""
	from erpnext import get_company_currency
	from erpnext.accounts.report.general_ledger.general_ledger import execute
	from frappe.www.printview import get_letter_head, get_print_style

	filters.presentation_currency = filters.presentation_currency or get_company_currency(filters.company)
	columns, data = execute(filters)[:2]
	rows = [frappe._dict(r) for r in data if isinstance(r, dict)]
	for r in rows:
		r.account = (r.account or "").replace("'", "")

	closing = rows[-1].balance if rows else 0
	letter_head_name = frappe.db.get_value("Letter Head", {"is_default": 1, "disabled": 0}, "name")
	letter_head = (
		get_letter_head(frappe._dict(letter_head=letter_head_name), 0) if letter_head_name else None
	)

	body = frappe.render_template(
		LEDGER_TEMPLATE, {"filters": filters, "data": rows, "letter_head": letter_head}
	)
	html = frappe.render_template(
		"frappe/www/printview.html",
		{"body": body, "css": get_print_style(), "title": _("Statement For {0}").format(filters.party[0])},
	)
	return html, closing or 0


def log_status(customer, mobile, file_url, status, response):
	try:
		frappe.get_doc(
			{
				"doctype": "Whatsapp Log",
				"doctype_name": "General Ledger",
				"document_name": customer,
				"customer": customer,
				"mobile_no": mobile,
				"url": file_url or "",
				"status": status,
				"response": (response or "")[:140],
			}
		).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(title=f"WhatsApp Log Error: General Ledger {customer}", message=frappe.get_traceback())
