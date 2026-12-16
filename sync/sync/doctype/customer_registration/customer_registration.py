# Copyright (c) 2026, RamjanAli Lal and contributors
# For license information, please see license.txt

"""Customer Registration (KYC) flow.

1. Staff create a record with company name, mobile and branch, then click
   "Send Form on WhatsApp". A one-time secret link is sent to the customer.
2. The customer opens /customer-registration?key=... (no login), fills the
   form, uploads KYC documents and submits.
3. Accounts reviews the record and approves it (creates the Customer,
   Address and Contact), sends it back for correction (new link), or rejects it.
"""

import base64
import hashlib
import re

import frappe
import requests
from frappe import _
from frappe.model.document import Document
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, cint, flt, get_datetime, get_url, now_datetime, nowdate

LINK_VALID_DAYS = 7
APPROVER_ROLES = ("Accounts Manager", "System Manager")
OPEN_STATUSES = ("Link Sent", "Sent Back")
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
ALLOWED_EXTENSIONS = ("pdf", "jpg", "jpeg", "png", "webp")
DOCUMENT_FIELDS = {
	"gst_certificate": "GST Registration Certificate",
	"pan_card": "Company / Proprietor PAN Card",
	"id_proof": "Director / Partner ID Proof",
	"cancelled_cheque": "Cancelled Cheque",
}

GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")

# Fields the customer may fill on the public form (everything else is staff-only).
CUSTOMER_FIELDS = (
	"company_name", "address", "city", "state", "pincode", "contact_person", "designation",
	"mobile_no", "alternate_phone", "email_id", "website",
	"gstin", "pan", "cin_llpin", "msme_no", "legal_structure", "established_year", "premises",
	"business_role", "primary_product", "account_mode", "credit_limit_requested", "credit_days_requested",
	"account_name", "bank_name", "account_no", "ifsc", "account_type",
	"trade_ref_1_name", "trade_ref_1_mobile", "trade_ref_2_name", "trade_ref_2_mobile",
	"signatory_name", "signatory_designation", "declaration_place",
)
REQUIRED_FIELDS = {
	"company_name": "Legal Company Name",
	"address": "Registered / Billing Address",
	"city": "City & District",
	"state": "State",
	"pincode": "Pincode",
	"contact_person": "Primary Contact Person",
	"designation": "Designation",
	"mobile_no": "Mobile / WhatsApp No.",
	"email_id": "Official Email ID",
	"gstin": "GSTIN",
	"pan": "PAN",
	"legal_structure": "Legal Structure",
	"business_role": "Business Role",
	"primary_product": "Primary Product / Service",
	"account_mode": "Account / Credit Mode",
	"account_name": "Beneficiary / Account Name",
	"bank_name": "Bank Name & Branch",
	"account_no": "Account No.",
	"ifsc": "IFSC",
	"account_type": "Account Type",
	"signatory_name": "Authorized Signatory Name",
	"signatory_designation": "Signatory Designation",
	"declaration_place": "Place",
}


class CustomerRegistration(Document):
	def validate(self):
		self.mobile_no = clean_mobile(self.mobile_no)
		if self.mobile_no and len(self.mobile_no) != 10:
			frappe.throw(_("Mobile / WhatsApp No. must be a 10-digit number."))
		for field in ("gstin", "pan", "ifsc"):
			if self.get(field):
				self.set(field, self.get(field).strip().upper())


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def clean_mobile(value):
	digits = re.sub(r"\D", "", value or "")
	if len(digits) == 12 and digits.startswith("91"):
		digits = digits[2:]
	elif len(digits) == 11 and digits.startswith("0"):
		digits = digits[1:]
	return digits


def hash_key(key):
	return hashlib.sha256((key or "").encode()).hexdigest()


def registration_url(key):
	base = get_url()
	# The site redirects http -> https; send the https link directly for public hosts.
	host = base.split("://", 1)[-1].split(":")[0]
	if base.startswith("http://") and host not in ("localhost", "127.0.0.1") and not host.endswith(".localhost"):
		base = "https://" + base[len("http://"):]
	return f"{base}/customer-registration?key={key}"


def new_link(doc):
	"""Give the record a fresh one-time key; returns the plain key (only the hash is stored)."""
	key = frappe.generate_hash(length=32)
	doc.registration_key = hash_key(key)
	doc.link_sent_on = now_datetime()
	doc.link_expires_on = add_days(now_datetime(), LINK_VALID_DAYS)
	return key


def get_by_key(key):
	"""The open registration for a link key, or None when the link is invalid, used or expired."""
	if not key or len(key) < 20:
		return None
	name = frappe.db.get_value("Customer Registration", {"registration_key": hash_key(key)}, "name")
	if not name:
		return None
	doc = frappe.get_doc("Customer Registration", name)
	if doc.status not in OPEN_STATUSES:
		return None
	if doc.link_expires_on and get_datetime(doc.link_expires_on) < now_datetime():
		return None
	return doc


def check_approver():
	if not set(APPROVER_ROLES) & set(frappe.get_roles()):
		frappe.throw(_("Only Accounts Manager can approve, send back or reject registrations."), frappe.PermissionError)


def send_whatsapp_template(doc, template_doctype, params):
	"""Send an approved WhatsApp template through the LogicFirst API set up in Configuration.

	The template is the enabled Configuration Details row whose Template Doctype is
	`template_doctype`; `params` fill its {{1}}, {{2}}, ... variables in order.
	Returns (ok, error).
	"""
	from sync.whatsapp import WHATSAPP_LANGUAGE, get_whatsapp_credentials

	credentials = get_whatsapp_credentials(template_doctype)
	if not credentials:
		return False, _("WhatsApp is not enabled for {0} in Configuration.").format(template_doctype)

	fields = {
		"receiverMobileNo": doc.mobile_no,
		"templateName": credentials["template_name"],
		"language": credentials.get("language") or WHATSAPP_LANGUAGE,
	}
	for i, value in enumerate(params, 1):
		fields[f"param{i}"] = str(value if value is not None else "")

	resp_data, ok, error = {}, False, None
	try:
		# Same multipart form as the invoice / payment senders, just without a file.
		response = requests.post(
			credentials["url"],
			headers={"x-api-key": credentials["api_key"]},
			files={k: (None, v) for k, v in fields.items()},
			timeout=60,
		)
		try:
			resp_data = response.json()
		except ValueError:
			resp_data = {"response": response.text[:500]}
		if not isinstance(resp_data, dict):
			resp_data = {"response": str(resp_data)[:500]}
		ok = response.ok
		if not ok:
			error = (
				resp_data.get("message") or resp_data.get("Message") or resp_data.get("error")
				or resp_data.get("response") or f"HTTP {response.status_code}"
			)
	except Exception as e:
		error = str(e)
		resp_data = {"error": error}

	try:
		frappe.get_doc({
			"doctype": "Whatsapp Log",
			"doctype_name": "Customer Registration",
			"customer": doc.customer,
			"document_name": doc.name,
			"status": "Sent" if ok else "Failed",
			"response": frappe.as_json(resp_data)[:140],
		}).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(frappe.get_traceback(), f"Whatsapp Log failed for {doc.name}")

	return ok, error


def send_registration_link(doc, key):
	"""Template (Configuration row "Customer Registration"):
	{{1}} = company name, {{2}} = registration link."""
	return send_whatsapp_template(doc, "Customer Registration", [doc.company_name, registration_url(key)])


def send_approval_message(doc, customer):
	"""Optional template (Configuration row "Customer"):
	{{1}} = company name, {{2}} = customer / account code.
	Skipped when no enabled "Customer" row exists."""
	return send_whatsapp_template(doc, "Customer", [doc.company_name, doc.account_code or customer.name])


def notify_approvers(doc):
	users = frappe.get_all(
		"Has Role",
		filters={"role": "Accounts Manager", "parenttype": "User"},
		pluck="parent",
		distinct=True,
	)
	users = [
		u for u in users
		if u not in ("Administrator", "Guest") and frappe.db.get_value("User", u, "enabled")
	]
	if not users:
		return
	from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification

	enqueue_create_notification(users, {
		"type": "Alert",
		"document_type": doc.doctype,
		"document_name": doc.name,
		"subject": _("Customer registration submitted by {0} — please verify").format(doc.company_name),
		"from_user": "Administrator",
	})


# ---------------------------------------------------------------------------
# Staff actions (desk)
# ---------------------------------------------------------------------------


@frappe.whitelist()
def send_link(name):
	doc = frappe.get_doc("Customer Registration", name)
	doc.check_permission("write")
	if doc.status not in ("Draft", "Link Sent"):
		frappe.throw(_("A link can only be sent for a Draft or Link Sent registration."))
	if not doc.mobile_no:
		frappe.throw(_("Enter the Mobile / WhatsApp No. first."))

	key = new_link(doc)
	doc.status = "Link Sent"
	doc.save()

	ok, error = send_registration_link(doc, key)
	return {"sent": ok, "error": error, "url": registration_url(key)}


@frappe.whitelist()
def send_back(name, remarks):
	check_approver()
	doc = frappe.get_doc("Customer Registration", name)
	if doc.status != "Submitted":
		frappe.throw(_("Only a Submitted registration can be sent back."))
	if not (remarks or "").strip():
		frappe.throw(_("Please write what the customer needs to correct."))

	doc.review_remarks = remarks.strip()
	key = new_link(doc)
	doc.status = "Sent Back"
	doc.save()

	ok, error = send_registration_link(doc, key)
	return {"sent": ok, "error": error, "url": registration_url(key)}


@frappe.whitelist()
def reject(name, remarks):
	check_approver()
	doc = frappe.get_doc("Customer Registration", name)
	if doc.status in ("Approved", "Rejected"):
		frappe.throw(_("This registration is already {0}.").format(doc.status))
	if not (remarks or "").strip():
		frappe.throw(_("Please give a reason for rejecting."))
	doc.review_remarks = remarks.strip()
	doc.registration_key = None
	doc.status = "Rejected"
	doc.save()
	return doc.status


@frappe.whitelist()
def approve(name):
	check_approver()
	doc = frappe.get_doc("Customer Registration", name)
	if doc.status != "Submitted":
		frappe.throw(_("Only a Submitted registration can be approved."))

	if not doc.customer_group or frappe.db.get_value("Customer Group", doc.customer_group, "is_group"):
		frappe.throw(_("Select a Customer Group (not a group heading) on the Office Use tab."))
	if not doc.sales_zone or frappe.db.get_value("Territory", doc.sales_zone, "is_group"):
		frappe.throw(_("Select a Sales Zone (not a group heading) on the Office Use tab."))

	is_credit = doc.account_mode == "Credit Account"
	if is_credit:
		if not doc.cheques_received:
			frappe.throw(_("Tick 'Original Security Cheques Received' before approving a credit account."))
		if flt(doc.approved_credit_limit) <= 0 or cint(doc.approved_credit_days) <= 0:
			frappe.throw(_("Enter the Approved Credit Limit and Approved Credit Days on the Office Use tab."))

	existing = frappe.db.get_value("Customer", {"tax_id": doc.gstin}, "name") if doc.gstin else None
	if existing:
		frappe.throw(_("Customer {0} already has GSTIN {1}.").format(existing, doc.gstin))
	if frappe.db.exists("Customer", {"customer_name": doc.company_name}):
		frappe.throw(_("A customer named {0} already exists.").format(doc.company_name))

	customer = make_customer(doc, is_credit)
	address = make_address(doc, customer)
	contact = make_contact(doc, customer)
	customer.db_set({"customer_primary_address": address.name, "customer_primary_contact": contact.name})
	copy_attachments(doc, customer)

	doc.customer = customer.name
	doc.status = "Approved"
	doc.approved_by = frappe.session.user
	doc.approved_on = now_datetime()
	if not doc.verified_by:
		doc.verified_by = frappe.session.user
	doc.registration_key = None
	doc.save()

	ok, error = send_approval_message(doc, customer)
	return {"customer": customer.name, "sent": ok, "error": error}


def make_customer(doc, is_credit):
	customer_type = {
		"Proprietorship": "Individual",
		"Partnership": "Partnership",
	}.get(doc.legal_structure, "Company")
	company = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")

	details = [
		f"PAN: {doc.pan}",
		f"GSTIN: {doc.gstin}",
		doc.cin_llpin and f"CIN / LLPIN: {doc.cin_llpin}",
		doc.msme_no and f"MSME / Udyam: {doc.msme_no}",
		f"Legal structure: {doc.legal_structure}",
		f"Business role: {doc.business_role}",
		f"Primary product: {doc.primary_product}",
		doc.account_code and f"Account code: {doc.account_code}",
		f"KYC: {doc.name}",
	]
	customer = frappe.get_doc({
		"doctype": "Customer",
		"customer_name": doc.company_name,
		"customer_type": customer_type,
		"customer_group": doc.customer_group,
		"territory": doc.sales_zone,
		"tax_id": doc.gstin,
		"website": doc.website,
		"customer_details": "\n".join(d for d in details if d),
	})
	if is_credit:
		customer.payment_terms = get_payment_terms(cint(doc.approved_credit_days))
		if company:
			customer.append("credit_limits", {"company": company, "credit_limit": flt(doc.approved_credit_limit)})
	customer.insert()
	return customer


def get_payment_terms(days):
	name = f"Credit {days} Days"
	if not frappe.db.exists("Payment Terms Template", name):
		frappe.get_doc({
			"doctype": "Payment Terms Template",
			"template_name": name,
			"terms": [{
				"invoice_portion": 100,
				"due_date_based_on": "Day(s) after invoice date",
				"credit_days": days,
				"description": name,
			}],
		}).insert(ignore_permissions=True)
	return name


def make_address(doc, customer):
	lines = [ln.strip() for ln in (doc.address or "").splitlines() if ln.strip()] or [doc.address or doc.city]
	line1 = lines[0][:240]
	line2 = ", ".join(lines[1:])[:240]
	if len(lines) == 1 and len(lines[0]) > 240:
		line2 = lines[0][240:480]
	address = frappe.get_doc({
		"doctype": "Address",
		"address_title": doc.company_name,
		"address_type": "Billing",
		"address_line1": line1,
		"address_line2": line2,
		"city": doc.city,
		"state": doc.state,
		"pincode": doc.pincode,
		"country": "India",
		"email_id": doc.email_id,
		"phone": doc.mobile_no,
		"is_primary_address": 1,
		"links": [{"link_doctype": "Customer", "link_name": customer.name}],
	})
	address.insert()
	return address


def make_contact(doc, customer):
	first, _sep, last = (doc.contact_person or doc.company_name).strip().partition(" ")
	contact = frappe.get_doc({
		"doctype": "Contact",
		"first_name": first,
		"last_name": last,
		"designation": doc.designation,
		"is_primary_contact": 1,
		"links": [{"link_doctype": "Customer", "link_name": customer.name}],
	})
	if doc.email_id:
		contact.append("email_ids", {"email_id": doc.email_id, "is_primary": 1})
	contact.append("phone_nos", {"phone": doc.mobile_no, "is_primary_mobile_no": 1})
	if doc.alternate_phone:
		contact.append("phone_nos", {"phone": doc.alternate_phone})
	contact.insert()
	return contact


def copy_attachments(doc, customer):
	for fieldname in DOCUMENT_FIELDS:
		file_url = doc.get(fieldname)
		if not file_url:
			continue
		file_name = frappe.db.get_value(
			"File",
			{"attached_to_doctype": doc.doctype, "attached_to_name": doc.name, "attached_to_field": fieldname},
			"file_name",
		) or file_url.rsplit("/", 1)[-1]
		frappe.get_doc({
			"doctype": "File",
			"file_url": file_url,
			"file_name": file_name,
			"is_private": 1,
			"attached_to_doctype": "Customer",
			"attached_to_name": customer.name,
		}).insert(ignore_permissions=True)


# ---------------------------------------------------------------------------
# Public form (guest, authorised only by the one-time link key)
# ---------------------------------------------------------------------------


def public_data(doc):
	"""What the public page may see: the customer's own fields, never staff-only ones."""
	data = {f: doc.get(f) for f in CUSTOMER_FIELDS}
	data["partners"] = [
		{k: p.get(k) for k in ("full_name", "designation", "mobile_no", "pan", "address")} for p in doc.partners
	]
	data["cheques"] = [{k: c.get(k) for k in ("cheque_no", "bank_name", "branch_city")} for c in doc.cheques]
	data["documents"] = {
		f: (
			frappe.db.get_value(
				"File",
				{"attached_to_doctype": doc.doctype, "attached_to_name": doc.name, "attached_to_field": f},
				"file_name",
			) if doc.get(f) else None
		)
		for f in DOCUMENT_FIELDS
	}
	data["status"] = doc.status
	data["review_remarks"] = doc.review_remarks if doc.status == "Sent Back" else None
	return data


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=60, seconds=60 * 60)
def upload_document(key, fieldname, filename, filedata):
	doc = get_by_key(key)
	if not doc:
		frappe.throw(_("This registration link is invalid or has expired."), frappe.PermissionError)
	if fieldname not in DOCUMENT_FIELDS:
		frappe.throw(_("Unknown document."))

	filename = re.sub(r"[^\w.\- ]", "_", (filename or "document"))[:80]
	ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
	if ext not in ALLOWED_EXTENSIONS:
		frappe.throw(_("Please upload a PDF or an image (JPG, PNG)."))
	if "," in (filedata or "")[:100]:
		filedata = filedata.split(",", 1)[1]
	try:
		content = base64.b64decode(filedata, validate=True)
	except Exception:
		frappe.throw(_("The file could not be read. Please try again."))
	if not content or len(content) > MAX_UPLOAD_BYTES:
		frappe.throw(_("Each file must be smaller than 5 MB."))

	file_doc = frappe.get_doc({
		"doctype": "File",
		"file_name": f"{fieldname}-{filename}",
		"is_private": 1,
		"attached_to_doctype": "Customer Registration",
		"attached_to_name": doc.name,
		"attached_to_field": fieldname,
		"content": content,
	}).insert(ignore_permissions=True)

	doc.db_set(fieldname, file_doc.file_url)
	# Remove the earlier upload(s) for this document slot.
	for old in frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": "Customer Registration",
			"attached_to_name": doc.name,
			"attached_to_field": fieldname,
			"name": ("!=", file_doc.name),
		},
		pluck="name",
	):
		frappe.delete_doc("File", old, ignore_permissions=True)
	return {"file_name": file_doc.file_name}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=20, seconds=60 * 60)
def submit_registration(key, data):
	doc = get_by_key(key)
	if not doc:
		frappe.throw(_("This registration link is invalid or has expired."), frappe.PermissionError)

	data = frappe.parse_json(data) or {}
	for field in CUSTOMER_FIELDS:
		value = data.get(field)
		if isinstance(value, str):
			value = value.strip()
		doc.set(field, value)

	doc.set("partners", [])
	for p in (data.get("partners") or [])[:10]:
		if (p.get("full_name") or "").strip():
			doc.append("partners", {
				"full_name": p.get("full_name", "").strip(),
				"designation": (p.get("designation") or "").strip(),
				"mobile_no": clean_mobile(p.get("mobile_no")),
				"pan": (p.get("pan") or "").strip().upper(),
				"address": (p.get("address") or "").strip(),
			})
	doc.set("cheques", [])
	if doc.account_mode == "Credit Account":
		for c in (data.get("cheques") or [])[:5]:
			if (c.get("cheque_no") or "").strip():
				doc.append("cheques", {
					"cheque_no": c.get("cheque_no", "").strip(),
					"bank_name": (c.get("bank_name") or "").strip(),
					"branch_city": (c.get("branch_city") or "").strip(),
				})
	else:
		doc.credit_limit_requested = 0
		doc.credit_days_requested = 0

	errors = validate_public_submission(doc, data)
	if errors:
		frappe.throw("<br>".join(errors), title=_("Please check the form"))

	doc.declaration_accepted = 1
	doc.declaration_date = nowdate()
	doc.submitted_on = now_datetime()
	doc.registration_key = None
	doc.status = "Submitted"
	doc.flags.ignore_permissions = True
	doc.save()
	notify_approvers(doc)
	return {"ok": True}


def validate_public_submission(doc, data):
	errors = [_("{0} is required.").format(label) for f, label in REQUIRED_FIELDS.items() if not doc.get(f)]

	doc.mobile_no = clean_mobile(doc.mobile_no)
	gstin, pan, ifsc = (doc.gstin or "").upper(), (doc.pan or "").upper(), (doc.ifsc or "").upper()
	doc.gstin, doc.pan, doc.ifsc = gstin, pan, ifsc
	if doc.mobile_no and len(doc.mobile_no) != 10:
		errors.append(_("Mobile / WhatsApp No. must be 10 digits."))
	if gstin and not GSTIN_RE.match(gstin):
		errors.append(_("GSTIN {0} is not a valid 15-character GSTIN.").format(gstin))
	if pan and not PAN_RE.match(pan):
		errors.append(_("PAN {0} is not a valid 10-character PAN.").format(pan))
	if gstin and pan and GSTIN_RE.match(gstin) and gstin[2:12] != pan:
		errors.append(_("PAN does not match the PAN inside the GSTIN."))
	if ifsc and not IFSC_RE.match(ifsc):
		errors.append(_("IFSC {0} is not valid (example: HDFC0001234).").format(ifsc))
	if doc.pincode and not re.match(r"^\d{6}$", doc.pincode):
		errors.append(_("Pincode must be 6 digits."))
	if doc.email_id and not frappe.utils.validate_email_address(doc.email_id):
		errors.append(_("Official Email ID is not valid."))

	needed = 1 if doc.legal_structure == "Proprietorship" else 2
	if len(doc.partners) < needed:
		errors.append(_("Please give details of at least {0} proprietor / partners / directors.").format(needed))
	for i, p in enumerate(doc.partners, 1):
		if not (p.designation and p.mobile_no and p.pan and p.address):
			errors.append(_("Partner / Director {0}: designation, mobile, PAN and address are required.").format(i))
		elif not PAN_RE.match(p.pan):
			errors.append(_("Partner / Director {0}: PAN is not valid.").format(i))

	if doc.account_mode == "Credit Account":
		if flt(doc.credit_limit_requested) <= 0 or cint(doc.credit_days_requested) <= 0:
			errors.append(_("Enter the credit limit and credit days you are requesting."))
		if len(doc.cheques) < 2 or any(not (c.bank_name and c.branch_city) for c in doc.cheques):
			errors.append(_("A credit account needs details of 2 security cheques (number, bank, branch)."))

	for f, label in DOCUMENT_FIELDS.items():
		if not doc.get(f):
			errors.append(_("Please upload: {0}.").format(label))

	if not data.get("declaration_accepted"):
		errors.append(_("Please accept the declaration."))
	return errors
