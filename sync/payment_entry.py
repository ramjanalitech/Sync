# import frappe
# import base64
# import requests
# from frappe.utils.pdf import get_pdf
# from frappe.utils import formatdate
# from frappe import _

# ## New Code 02/06/2025

# @frappe.whitelist()
# def send_whatsapp_on_payment_submit(doc, method=None):
#     if isinstance(doc, str):
#         doc = frappe.get_doc("Payment Entry", doc)

#     if not doc.party_mobile:
#         frappe.throw(_("Contact number is missing. Please update the party's mobile number."))

#     # Get WhatsApp credentials
#     # frappe.msgprint(f"doc.branch: {doc.branch}")
#     authtoken, password = get_messagerider_credentials(doc.branch)

#     # Skip sending if credentials are not returned (i.e., payment_entry is not enabled or not configured)
#     if not authtoken or not password:
#         frappe.msgprint(_("WhatsApp sending is skipped as it's not enabled or not configured for this branch."))
#         return

#     # Generate PDF and attach to Payment Entry
#     html = frappe.get_print("Payment Entry", doc.name)
#     pdf_content = get_pdf(html)

#     file_name = f"{frappe.generate_hash('', 5)}.pdf"
#     file_doc = frappe.get_doc({
#         "doctype": "File",
#         "file_name": file_name,
#         "attached_to_doctype": "Payment Entry",
#         "attached_to_name": doc.name,
#         "is_private": 0,
#         "content": pdf_content
#     })
#     file_doc.save(ignore_permissions=True)
#     frappe.db.commit()

#     # Format WhatsApp message
#     amount = f"Rs. {(doc.paid_amount or 0):,.2f}"
#     payment_date = formatdate(doc.posting_date) if doc.posting_date else "Not Mentioned"

#     # Entry type based message
#     if doc.payment_type == "Pay":
#         message = (
#             f"Dear *{doc.party_name}*, we have paid a payment of *{amount}* on *{payment_date}* "
#             f"against Payment Entry *{doc.name}*. Thank you!"
#         )
#     else:
#         message = (
#             f"Dear *{doc.party_name}*, we have received a payment of *{amount}* on *{payment_date}* "
#             f"against Payment Entry *{doc.name}*. Thank you!"
#         )
#     # Prepare payload
#     payload = {
#         "authtoken": authtoken,
#         "Password": password,
#         "Message": message,
#         "receiverMobileNo": doc.party_mobile
#     }

#     files = {
#         "Uploadfile": (file_name, pdf_content, "application/pdf")
#     }

#     # Send the WhatsApp message
#     # response = requests.post(
#     #     "https://wbcapi.messagerider.com/MessageRider/SendMsg",
#     #     data=payload,
#     #     files=files
#     # )

#     config = frappe.get_doc("Configuration")
#     url1 = config.url

#     if not url1:
#         frappe.throw("Please configure URL in Configuration.")

#     response = requests.post(
#         url1,
#         data=payload,
#         files=files
#     )

#     try:
#         resp_data = response.json()
#     except Exception:
#         resp_data = {}

#     if response.status_code == 200 and resp_data.get("Status") == 1:
#         frappe.msgprint(_("✅ WhatsApp message sent successfully to {0}").format(doc.party_mobile))
#         doc.add_comment("Comment", text=f"WhatsApp message sent to {doc.party_mobile}.")
#     else:
#         error_msg = resp_data.get("ErrorMessage") or resp_data.get("Message") or "Unknown error"
#         frappe.msgprint(_("❌ Failed to send WhatsApp message. Reason: {0}").format(error_msg))

#         # Optional logging for debug
#         frappe.log_error(
#             title="WhatsApp Send Failure - Payment Entry",
#             message=f"Status Code: {response.status_code}\nResponse: {response.text}\nPayload: {payload}"
#         )

# def get_messagerider_credentials(branch_name):
#     config = frappe.get_doc("Configuration")
#     if not config:
#         frappe.throw("No Configuration document found.")

#     # config_doc = frappe.get_doc("Configuration", config[0].name)

#     # If payment_entry is not enabled, return None to indicate WhatsApp sending should be skipped
#     if config.payment_entry != 1:
#         return None, None

#     for row in config.configuration_details:
#         if row.branch == branch_name:
#             return row.authtoken, row.password

#     return None, None  # Credentials not found, skip sending



import frappe
import requests

from frappe import _
from frappe.utils import formatdate
from frappe.utils.pdf import get_pdf


WHATSAPP_API_URL = "https://whatsappbusinessapi.logicfirst.in/business"
WHATSAPP_LANGUAGE = "en_US"


# ---------------------------------------------------------
# 1. GET WHATSAPP CONFIGURATION
# ---------------------------------------------------------

def get_payment_whatsapp_credentials():

    config = frappe.get_single("Configuration")

    # Find enabled Payment Entry template
    template_row = next(
        (
            row for row in config.configuration_details
            if row.template_doctype == "Payment Entry"
            and row.enable
        ),
        None
    )

    # Skip if Payment Entry WhatsApp is disabled
    if not template_row:
        return None

    api_key = config.get_password("api_key")

    if not api_key:
        frappe.throw(_("WhatsApp API Key is missing in Configuration."))

    if not template_row.template_name:
        frappe.throw(_("Payment Entry WhatsApp template is missing."))

    return {
        "api_key": api_key,
        "template_name": template_row.template_name,
        "language": WHATSAPP_LANGUAGE,
        "url": config.url or WHATSAPP_API_URL
    }


# ---------------------------------------------------------
# 2. GENERATE PAYMENT ENTRY PDF
# ---------------------------------------------------------

def generate_payment_entry_pdf(doc):

    # Get default print format
    print_format = frappe.db.get_value(
        "Property Setter",
        {
            "doc_type": "Payment Entry",
            "property": "default_print_format"
        },
        "value"
    ) or "Standard"

    # Generate HTML
    html = frappe.get_print(
        "Payment Entry",
        doc.name,
        print_format=print_format
    )

    # Convert HTML to PDF
    pdf_content = get_pdf(html)

    # Generate PDF filename
    file_name = f"{doc.name.replace('/', '-')}.pdf"

    # Save PDF as ERPNext File
    file_doc = frappe.get_doc({
        "doctype": "File",
        "file_name": file_name,
        "attached_to_doctype": "Payment Entry",
        "attached_to_name": doc.name,
        "is_private": 1,
        "content": pdf_content
    })

    file_doc.insert(ignore_permissions=True)

    return file_name, pdf_content, file_doc.file_url


# ---------------------------------------------------------
# 3. GET PAYMENT ENTRY TEMPLATE PARAMETERS
# ---------------------------------------------------------

def get_payment_template_parameters(doc):
    """
    Suggested WhatsApp template:

    Dear {{1}}, payment of Rs. {{2}} was {{3}}
    on {{4}}. Thank you!

    Parameter 1: Party Name
    Parameter 2: Payment Amount
    Parameter 3: Received / Paid
    Parameter 4: Posting Date
    """

    party_name = doc.party_name or doc.party

    amount = f"{doc.paid_amount or 0:,.2f}"

    payment_status = (
        "received"
        if doc.payment_type == "Receive"
        else "paid"
    )

    payment_date = (
        formatdate(doc.posting_date, "dd-MM-yyyy")
        if doc.posting_date
        else "Not Mentioned"
    )

    return {
        "param1": party_name,
        "param2": amount,
        "param3": payment_status,
        "param4": payment_date
    }


# ---------------------------------------------------------
# 4. AUTOMATIC WHATSAPP ON PAYMENT ENTRY SUBMIT
# ---------------------------------------------------------

@frappe.whitelist()
def send_whatsapp_on_payment_submit(doc, method=None):

    if isinstance(doc, str):
        doc = frappe.get_doc("Payment Entry", doc)

    result = send_payment_whatsapp(doc.name)

    if result.get("status") == "Sent":

        frappe.msgprint(
            _("WhatsApp request submitted successfully to {0}.").format(
                doc.party_mobile
            )
        )

        doc.add_comment(
            "Comment",
            text=f"WhatsApp request submitted to {doc.party_mobile}."
        )

    elif result.get("status") == "Skipped":

        frappe.logger("whatsapp").info(
            f"WhatsApp sending skipped for {doc.name}: "
            f"{result.get('message')}"
        )

    else:

        frappe.msgprint(
            _("WhatsApp sending failed: {0}").format(
                result.get("message")
            ),
            indicator="red"
        )


# ---------------------------------------------------------
# 5. SEND PAYMENT ENTRY WHATSAPP
# ---------------------------------------------------------

@frappe.whitelist()
def send_payment_whatsapp(docname):

    doc = frappe.get_doc("Payment Entry", docname)

    # Validate mobile number
    if not doc.party_mobile:
        frappe.throw(
            _("Contact number is missing. Please update the party's mobile number.")
        )

    # Fetch common API credentials and Payment Entry template
    credentials = get_payment_whatsapp_credentials()

    # Skip if disabled
    if not credentials:
        return {
            "status": "Skipped",
            "message": "WhatsApp is disabled for Payment Entry."
        }

    file_url = ""

    try:

        # Generate PDF
        file_name, pdf_content, file_url = generate_payment_entry_pdf(doc)

        # Get template parameters
        parameters = get_payment_template_parameters(doc)

        # Prepare multipart form-data
        payload = {
            "receiverMobileNo": str(doc.party_mobile),
            "templateName": credentials["template_name"],
            "language": credentials["language"],
            "param1": parameters["param1"],
            "param2": parameters["param2"],
            "param3": parameters["param3"],
            "param4": parameters["param4"]
        }

        # API Headers
        headers = {
            "x-api-key": credentials["api_key"]
        }

        # Attach PDF
        files = {
            "UploadFile": (
                file_name,
                pdf_content,
                "application/pdf"
            )
        }

        # Send WhatsApp request
        response = requests.post(
            credentials["url"],
            headers=headers,
            data=payload,
            files=files,
            timeout=60
        )

        # Parse API response
        try:
            response_data = response.json()
        except ValueError:
            response_data = {
                "response": response.text
            }

        # Check HTTP response
        if response.ok:

            log_payment_whatsapp_status(
                doc,
                "Sent",
                response_data,
                file_url
            )

            return {
                "status": "Sent",
                "message": (
                    f"WhatsApp request submitted for {doc.party_mobile}."
                ),
                "api_response": response_data
            }

        else:

            error_message = (
                response_data.get("message")
                or response_data.get("Message")
                or response_data.get("error")
                or response.text
                or "Unknown API error"
            )

            log_payment_whatsapp_status(
                doc,
                "Failed",
                response_data,
                file_url
            )

            return {
                "status": "Failed",
                "message": error_message,
                "api_response": response_data
            }

    except requests.exceptions.Timeout:

        error_message = "WhatsApp API request timed out."

        log_payment_whatsapp_status(
            doc,
            "Failed",
            {"error": error_message},
            file_url
        )

        frappe.log_error(
            frappe.get_traceback(),
            f"WhatsApp Payment Entry Timeout: {doc.name}"
        )

        return {
            "status": "Failed",
            "message": error_message
        }

    except Exception as e:

        error_message = str(e)

        log_payment_whatsapp_status(
            doc,
            "Failed",
            {"error": error_message},
            file_url
        )

        frappe.log_error(
            frappe.get_traceback(),
            f"WhatsApp Payment Entry Error: {doc.name}"
        )

        return {
            "status": "Failed",
            "message": error_message
        }


# ---------------------------------------------------------
# 6. WHATSAPP LOG
# ---------------------------------------------------------

def log_payment_whatsapp_status(
    doc,
    status,
    response_data,
    file_url=None
):

    try:

        frappe.get_doc({
            "doctype": "Whatsapp Log",
            "doctype_name": "Payment Entry",
            "document_name": doc.name,
            "customer": doc.party,
            "mobile_no": doc.party_mobile,
            "url": file_url or "",
            "status": status,
            "response": frappe.as_json(response_data)
        }).insert(ignore_permissions=True)

    except Exception:

        frappe.log_error(
            frappe.get_traceback(),
            f"WhatsApp Log Error: Payment Entry {doc.name}"
        )


# import frappe
# from frappe import _


@frappe.whitelist()
def send_payment_whatsapp_manual(docname):
    """
    Manually send Payment Entry PDF through WhatsApp.
    """

    if not docname:
        frappe.throw(_("Payment Entry is required."))

    doc = frappe.get_doc("Payment Entry", docname)

    if doc.docstatus != 1:
        frappe.throw(_("Only submitted Payment Entries can be sent via WhatsApp."))

    if not frappe.has_permission("Payment Entry", "read", doc):
        frappe.throw(_("You do not have permission to access this Payment Entry."))

    # Call the existing WhatsApp sending function
    result = send_payment_whatsapp(docname)

    if result:
        return {
            "status": "Sent",
            "message": _("WhatsApp request processed successfully.")
        }

    return {
        "status": "Failed",
        "message": _("WhatsApp message could not be sent. Please check WhatsApp Log.")
    }