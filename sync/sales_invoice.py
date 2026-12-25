import frappe
import secrets
from sync.mop_otp import (
    MOP_OTP_MOBILE,
    get_mop_items,
    is_mop_approval_valid,
    is_mop_otp_enabled,
    send_mop_sms,
)

@frappe.whitelist()
def get_last_rates(customer, item_code):
    selling_rate = frappe.db.sql("""
        SELECT sii.rate FROM `tabSales Invoice Item` sii
        JOIN `tabSales Invoice` si ON sii.parent = si.name
        WHERE sii.item_code = %s AND si.customer = %s
        AND si.docstatus = 1
        ORDER BY si.posting_date DESC, si.modified DESC
        LIMIT 1
    """, (item_code, customer), as_dict=1)

    purchase_rate = frappe.db.sql("""
        SELECT pii.rate FROM `tabPurchase Invoice Item` pii
        JOIN `tabPurchase Invoice` pi ON pii.parent = pi.name
        WHERE pii.item_code = %s AND pi.docstatus = 1
        ORDER BY pi.posting_date DESC, pi.modified DESC
        LIMIT 1
    """, (item_code,), as_dict=1)

    return {
        "selling_rate": selling_rate[0].rate if selling_rate else None,
        "purchase_rate": purchase_rate[0].rate if purchase_rate else None
    }

# ============================================================
# OVERDUE CUSTOMER OTP
#
# A customer with an overdue invoice needs an OTP before a new Sales Invoice
# can be saved. The result is kept in the "By Pass" field, which only the
# server decides (see validate_overdue).
# ============================================================

OVERDUE_OTP_EXPIRY = 300  # 5 minutes
OVERDUE_OTP_MAX_ATTEMPTS = 5


def is_overdue_otp_enabled():
    """Configuration > Overdue Invoice OTP. Unticked = no overdue check at all."""
    return bool(frappe.utils.cint(frappe.db.get_single_value("Configuration", "overdue_invoice_otp")))


def _overdue_key(kind, customer):
    return f"overdue_{kind}:{frappe.session.user}:{customer}"


def get_overdue_invoices(customer, exclude=None):
    """Submitted, unpaid invoices of the customer that are past their due date."""
    si = frappe.qb.DocType("Sales Invoice")
    query = (
        frappe.qb.from_(si)
        .select(si.name)
        .where(si.customer == customer)
        .where(si.docstatus == 1)
        .where(si.outstanding_amount > 0)
        # The status is only refreshed once a day, so the due date is checked too.
        .where((si.status == "Overdue") | (si.due_date < frappe.utils.nowdate()))
        .orderby(si.due_date)
    )
    if exclude:
        query = query.where(si.name != exclude)
    return query.run(pluck=True)


def is_overdue_already_approved(name, customer):
    """True when the saved invoice was approved earlier for this same customer."""
    if not name:
        return False
    saved = frappe.db.get_value("Sales Invoice", name, ["customer", "by_pass"], as_dict=True)
    return bool(saved and saved.by_pass and saved.customer == customer)


def _check_invoice_permission():
    if not (
        frappe.has_permission("Sales Invoice", "create")
        or frappe.has_permission("Sales Invoice", "write")
    ):
        frappe.throw("Not permitted.", frappe.PermissionError)


@frappe.whitelist()
def check_overdue_approval(customer, name=None):
    _check_invoice_permission()

    if not is_overdue_otp_enabled():
        return {"enabled": False, "required": False, "approved": True, "invoices": []}

    invoices = get_overdue_invoices(customer, exclude=name)
    approved = (
        not invoices
        or is_overdue_already_approved(name, customer)
        or bool(frappe.cache().get_value(_overdue_key("approval", customer)))
    )
    return {"enabled": True, "required": bool(invoices), "approved": approved, "invoices": invoices}


@frappe.whitelist()
def send_overdue_otp(customer):
    _check_invoice_permission()

    otp = str(secrets.randbelow(900000) + 100000)
    otp_key = _overdue_key("otp", customer)

    frappe.cache().delete_value(_overdue_key("attempts", customer))
    frappe.cache().set_value(otp_key, otp, expires_in_sec=OVERDUE_OTP_EXPIRY)

    # Same WhatsApp provider, template and mobile number as the MOP OTP.
    result = send_mop_sms(otp)

    if not result.get("success"):
        frappe.cache().delete_value(otp_key)
        return {"success": False, "message": result.get("error") or "Unable to send OTP."}

    return {"success": True, "mobile": MOP_OTP_MOBILE}


@frappe.whitelist()
def verify_overdue_otp(customer, otp):
    _check_invoice_permission()

    cache = frappe.cache()
    otp_key = _overdue_key("otp", customer)
    attempts_key = _overdue_key("attempts", customer)

    cached_otp = cache.get_value(otp_key)
    if not cached_otp:
        return {"verified": False, "message": "OTP expired or not found. Please save again to get a new OTP."}

    if str(cached_otp) != str(otp or "").strip():
        attempts = frappe.utils.cint(cache.get_value(attempts_key)) + 1
        if attempts >= OVERDUE_OTP_MAX_ATTEMPTS:
            cache.delete_value(otp_key)
            cache.delete_value(attempts_key)
            return {"verified": False, "message": "Too many wrong attempts. Please save again to get a new OTP."}
        cache.set_value(attempts_key, attempts, expires_in_sec=OVERDUE_OTP_EXPIRY)
        return {"verified": False, "message": "Invalid OTP."}

    cache.delete_value(otp_key)
    cache.delete_value(attempts_key)
    cache.set_value(_overdue_key("approval", customer), 1, expires_in_sec=OVERDUE_OTP_EXPIRY)
    return {"verified": True}


def validate_overdue(doc, method=None):
    """Server-side overdue check. The By Pass value sent by the browser is not trusted."""
    if not doc.customer or not doc.meta.has_field("by_pass"):
        return

    if is_overdue_already_approved(None if doc.is_new() else doc.name, doc.customer):
        doc.by_pass = 1
        return

    doc.by_pass = 0

    if not is_overdue_otp_enabled():
        return

    if not get_overdue_invoices(doc.customer, exclude=doc.name):
        return

    approval_key = _overdue_key("approval", doc.customer)
    if not frappe.cache().get_value(approval_key):
        frappe.throw(
            f"Customer {frappe.bold(frappe.utils.escape_html(doc.customer_name or doc.customer))} "
            "has overdue invoices. OTP verification is required to save this Sales Invoice.",
            title="OTP Required",
        )

    doc.by_pass = 1
    # One OTP approves one invoice. Used up only once the invoice is really saved.
    frappe.db.after_commit.add(lambda: frappe.cache().delete_value(approval_key))


def validate_mop(doc, method=None):
    """
    Server-side MOP validation.

    Rules:
    - Configuration.mop_otp unchecked -> bypass OTP
    - Rate >= MOP -> normal save/submit
    - Rate < MOP -> valid OTP approval required
    """

    # MOP OTP disabled
    if not is_mop_otp_enabled():
        return

    # Find items where Rate < MOP
    mop_items = get_mop_items(doc)

    # No MOP violation
    if not mop_items:
        return

    # OTP approval exists
    if is_mop_approval_valid(mop_items):
        return

    frappe.throw(
        "MOP approval is required because one or more item "
        "rates are below the Minimum Offer Price (MOP). "
        "Please verify the OTP."
    )