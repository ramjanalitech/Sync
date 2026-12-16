import frappe

from sync.sync.doctype.customer_registration.customer_registration import (
	DOCUMENT_FIELDS,
	LINK_VALID_DAYS,
	get_by_key,
	public_data,
)

no_cache = 1
sitemap = 0


def get_context(context):
	context.no_cache = 1
	key = frappe.form_dict.get("key") or ""
	doc = get_by_key(key)
	context.valid = bool(doc)
	context.title = "Customer Registration"
	context.link_days = LINK_VALID_DAYS
	if doc:
		context.registration = frappe.as_json({
			"key": key,
			"data": public_data(doc),
			"documents": DOCUMENT_FIELDS,
		}).replace("</", "<\\/")
	return context
