import frappe
import base64
import requests
from frappe.utils.pdf import get_pdf
from frappe.utils import formatdate
from frappe.utils import get_files_path, get_url
from frappe import _

@frappe.whitelist()
def generate_pdf_and_send_whatsapp_on_submit(doc, method=None):
    # Call the shared utility
    # send_invoice_whatsapp(doc.name)
    result = send_invoice_whatsapp(doc.name)
    if result.get("status") == "Sent":
        frappe.msgprint(_("WhatsApp message sent successfully to {0}").format(doc.contact_mobile))
    else:
        frappe.msgprint(_("Failed to send WhatsApp message. Reason: {0}").format(result.get("message")))

@frappe.whitelist()
def send_invoice_whatsapp_button(docname):
    doc = frappe.get_doc("Sales Invoice", docname)

    invoice = {
        "name": doc.name,
        "customer": doc.customer,
        "contact_mobile": doc.contact_mobile
    }

    if not doc.contact_mobile:
        frappe.throw(_("Contact number is missing. Please update the customer's mobile number."))

    # Optional: log or debug
    frappe.msgprint(f"Sending WhatsApp for invoice: {invoice['name']}")
    
    return send_invoice_whatsapp(invoice)

def get_messagerider_credentials(branch_name):
    config = frappe.get_doc("Configuration")
    # If Sales Invoice is not enabled, return None to indicate WhatsApp sending should be skipped
    if config.sales_invoice != 1:
        return None, None
        
    for row in config.configuration_details:
        if row.branch == branch_name:
            return row.authtoken, row.password
    frappe.throw(f"No MessageRider credentials found for branch: {branch_name}")

def send_invoice_whatsapp(docname):
    doc = frappe.get_doc("Sales Invoice", docname)

    # Generate PDF
    print_format = frappe.db.get_value(
        "Property Setter",
        {"doc_type": "Sales Invoice", "property": "default_print_format"},
        "value"
    ) or "Standard"

    # Generate HTML using that print format
    html = frappe.get_print(
        "Sales Invoice",
        doc.name,
        print_format=print_format
    )

    # Convert HTML to PDF
    pdf_content = get_pdf(html)

    # Save File
    file_name = f"{frappe.generate_hash('', 5)}.pdf"
    file_doc = frappe.get_doc({
        "doctype": "File",
        "file_name": file_name,
        "attached_to_doctype": "Sales Invoice",
        "attached_to_name": doc.name,
        "is_private": 0,
        "content": pdf_content
    })
    file_doc.save(ignore_permissions=True)
    frappe.db.commit()

    # WhatsApp message
    customer_name = doc.customer_name or doc.customer
    amount = f"Rs. {(doc.rounded_total or 0):,.2f}"
    # due_date = doc.due_date or "Not Mentioned"
    due_date = formatdate(doc.due_date) if doc.due_date else "Not Mentioned"

    message = (
        f"Dear {customer_name}, your Sales Invoice *{doc.name}* amount is *{amount}* "
        f"and the due date is *{due_date}*. Thank you!"
    )
    

    # Fetch credentials based on branch
    authtoken, password = get_messagerider_credentials(doc.branch)

    payload = {
        # "authtoken": "0000091",
        # "Password": "Admin@#1",
        "authtoken": authtoken,
        "Password": password,
        "Message": message,
        "receiverMobileNo": doc.contact_mobile
    }
    # frappe.msgprint(f"payload :{payload}")
    files = {
        "Uploadfile": (file_name, pdf_content, "application/pdf")
    }

    config = frappe.get_doc("Configuration")
    whatsapp_url = config.url

    if not whatsapp_url:
        frappe.throw("Please configure URL in Configuration.")

    response = requests.post(
        whatsapp_url,
        data=payload,
        files=files
    )

    try:
        resp_data = response.json()
    except Exception:
        resp_data = {}

    # if response.status_code == 200 and resp_data.get("Status") == 1:
    #     return {
    #         "status": "Sent",
    #         "message": f"WhatsApp sent to {doc.contact_mobile}.",
    #         "api_response": resp_data
    #     }
    # else:
    #     error_msg = resp_data.get("ErrorMessage") or resp_data.get("Message") or "Unknown error"
    #     return {
    #         "status": "Failed",
    #         "message": f"WhatsApp failed: {error_msg}",
    #         "api_response": resp_data
    #     }

    file_url = file_doc.file_url

    if response.status_code == 200 and resp_data.get("Status") == 1:
        log_whatsapp_status(doc, "Sent", resp_data, file_url)
        return {
            "status": "Sent",
            "message": f"WhatsApp sent to {doc.contact_mobile}.",
            "api_response": resp_data
        }
    else:
        log_whatsapp_status(doc, "Failed", resp_data, file_url)
        error_msg = resp_data.get("ErrorMessage") or resp_data.get("Message") or "Unknown error"
        return {
            "status": "Failed",
            "message": f"WhatsApp failed: {error_msg}",
            "api_response": resp_data
        }

@frappe.whitelist()
def send_whatsapp_with_pdf(file_url, file_name, doc):
    try:
        full_url = get_url() + file_url
        response = requests.get(full_url)
        file_bytes = response.content

        # Compose WhatsApp message
        customer_name = doc.customer_name or doc.customer
        amount = f"₹{doc.rounded_total:,.2f}"
        due_date = doc.due_date or "Not Mentioned"

        message = (
            f"Dear {customer_name}, your Sales Invoice *{doc.name}* amount is *{amount}* "
            f"and the due date is *{due_date}*. Thank you!"
        )

        payload = {
            "authtoken": "0000091",
            "Password": "Admin@#1",
            #"Message": f"Invoice {doc.name}",
            "Message": message,
            "receiverMobileNo": doc.contact_mobile  # Ensure this field exists
        }

        files = {
            "Uploadfile": (file_name, file_bytes, "application/pdf")
        }

        resp = requests.post(
            "http://wb3api.messagerider.com/MessageRider/SendMsg",
            data=payload,
            files=files
        )

        try:
            resp_data = resp.json()
        except Exception:
            resp_data = {}

        if resp.status_code == 200 and resp_data.get("Status") == 1:
            frappe.logger().info(f"WhatsApp sent successfully for {doc.name}")
        else:
            err_msg = resp_data.get("ErrorMessage") or resp_data.get("Message") or "Unknown error"
            frappe.logger().error(f"WhatsApp failed for {doc.name}: {err_msg}")

    except Exception:
        frappe.log_error(frappe.get_traceback(), f"Error sending WhatsApp for {doc.name}")

# Save WhatsApp log
def log_whatsapp_status(doc, status, response_data, file_url=None):
    try:
        frappe.get_doc({
            "doctype": "Whatsapp Log",
            "doctype_name": "Sales Invoice",
            "customer": doc.customer,
            "document_name": doc.name,
            "url": file_url or "",
            "status": status,
            "response": frappe.as_json(response_data)
        }).insert(ignore_permissions=True)
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), f"Failed to log WhatsApp message for {doc.name}")
