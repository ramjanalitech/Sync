import frappe


def execute():
    """By Pass on Sales Invoice is set by the overdue OTP only: not editable, not copied."""
    name = frappe.db.get_value("Custom Field", {"dt": "Sales Invoice", "fieldname": "by_pass"})
    if not name:
        return

    field = frappe.get_doc("Custom Field", name)
    field.read_only = 1
    field.no_copy = 1
    field.save(ignore_permissions=True)
