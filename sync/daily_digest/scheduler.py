import frappe

from frappe.utils import add_days, nowdate, getdate

from sync.daily_digest.report import (
    execute_standard_report,
    apply_selected_columns,
)
from sync.daily_digest.inventory_summary import get_inventory_summary
from sync.daily_digest.stock_summary import get_stock_summary
from sync.daily_digest.purchase_summary import get_purchase_summary
from sync.daily_digest.receivables import get_receivables
# from sync.daily_digest.email_summary import get_email_summary

from sync.daily_digest.email_summary import get_email_summary
from frappe.utils import formatdate

from sync.daily_digest.sales_summary import (
    get_sales_summary,
)

from sync.daily_digest.sales_invoice import (
    get_daily_sales_invoice_list,
)

from sync.daily_digest.payment_collection import (
    get_payment_collection,
)

CUSTOM_REPORTS = {
    "Sales Summary": get_sales_summary,
    "Receivables": get_receivables,
    "Stock Summary": get_stock_summary,
    "Inventory Summary": get_inventory_summary,
    "Purchase Summary": get_purchase_summary,
    "Payment Collection": get_payment_collection,
    "Daily Sales Invoice List": get_daily_sales_invoice_list,
}


def get_digest_setting():
    if not frappe.db.exists("DocType", "Daily Digest Setting"):
        return None

    setting = frappe.get_doc("Daily Digest Setting")

    if not setting.enabled:
        return None

    return setting


def get_recipients(setting):
    recipients = []

    for row in (setting.get("recipients") or []):
        if row.enabled and row.email_address:
            recipients.append(row.email_address.strip())

    return list(dict.fromkeys(recipients))


def get_enabled_reports(setting):
    reports = []

    for row in (setting.get("reports") or []):
        if not row.enabled or not row.report_name:
            continue

        reports.append({
            "report_name": row.report_name,
            "selected_columns": row.get("selected_columns"),
            "display_order": row.get("display_order") or 0,
        })

    return sorted(
        reports,
        key=lambda item: item["display_order"]
    )


# def build_digest(company, from_date, to_date, report_rows):
#     sections = []
#     errors = []

#     for report_config in report_rows:

#         report_name = report_config["report_name"]

#         try:
#             if report_name in CUSTOM_REPORTS:
#                 if report_name == "Payment Collection":
#                     report_data = get_payment_collection(
#                         company,
#                         from_date,
#                         to_date
#                     )

#                 elif report_name == "Daily Sales Invoice List":
#                     report_data = get_daily_sales_invoice_list(
#                         company,
#                         from_date,
#                         to_date
#                     )
#             else:
#                 if not frappe.db.exists("Report", report_name):
#                     frappe.throw(
#                         f"Report '{report_name}' does not exist."
#                     )

#                 report_data = execute_standard_report(
#                     report_name,
#                     company,
#                     from_date,
#                     to_date
#                 )

#             report_data = apply_selected_columns(
#                 report_data,
#                 report_config.get("selected_columns")
#             )

#             sections.append(report_data)

#         except Exception:
#             error_message = frappe.get_traceback()

#             frappe.log_error(
#                 title=f"Daily Digest Report Error: {report_name}",
#                 message=error_message
#             )

#             errors.append({
#                 "report_name": report_name,
#                 "message": str(frappe.get_traceback().splitlines()[-1]),
#             })

#     return sections, errors


# def build_digest(company, from_date, to_date, report_rows):

#     sections = []
#     errors = []

#     for report_config in report_rows:

#         report_name = report_config["report_name"].strip()

#         try:

#             # Execute custom Python reports
#             if report_name in CUSTOM_REPORTS:

#                 report_data = CUSTOM_REPORTS[report_name](
#                     company,
#                     from_date,
#                     to_date
#                 )

#             # Execute standard ERPNext reports
#             else:

#                 if not frappe.db.exists("Report", report_name):
#                     frappe.throw(
#                         f"Report '{report_name}' does not exist."
#                     )

#                 report_data = execute_standard_report(
#                     report_name,
#                     company,
#                     from_date,
#                     to_date
#                 )

#             # Apply selected columns
#             report_data = apply_selected_columns(
#                 report_data,
#                 report_config.get("selected_columns")
#             )

#             sections.append(report_data)

#         except Exception:

#             error_message = frappe.get_traceback()

#             frappe.log_error(
#                 title=f"Daily Digest Report Error: {report_name}",
#                 message=error_message
#             )

#             errors.append({
#                 "report_name": report_name,
#                 "message": error_message.splitlines()[-1],
#             })

#     return sections, errors


def build_digest(company, from_date, to_date, report_rows):

    sections = []
    errors = []

    for report_config in report_rows:

        report_name = report_config["report_name"].strip()

        try:

            if report_name in CUSTOM_REPORTS:

                report_data = CUSTOM_REPORTS[report_name](
                    company,
                    from_date,
                    to_date
                )

            else:

                if not frappe.db.exists("Report", report_name):
                    frappe.throw(
                        f"Report '{report_name}' does not exist."
                    )

                report_data = execute_standard_report(
                    report_name,
                    company,
                    from_date,
                    to_date
                )

            # Selected columns for normal reports only.
            # if report_data.get("report_type") != "sales_summary":
            if report_data.get("report_type") not in (
                "sales_summary",
                "payment_collection",
                "receivables",
                "stock_summary",
                "purchase_summary",
                "inventory_summary",
            ):

                report_data = apply_selected_columns(
                    report_data,
                    report_config.get("selected_columns")
                )
                report_data = apply_selected_columns(
                    report_data,
                    report_config.get("selected_columns")
                )

            sections.append(report_data)

        except Exception:

            error_message = frappe.get_traceback()

            frappe.log_error(
                title=f"Daily Digest Report Error: {report_name}",
                message=error_message
            )

            errors.append({
                "report_name": report_name,
                "message": error_message.splitlines()[-1],
            })

    return sections, errors


def render_digest_html(context):
    return frappe.render_template(
        "templates/emails/daily_digest.html",
        context
    )


def generate_digest_pdf(html):
    """Generate one consolidated PDF for all report sections."""

    from frappe.utils.pdf import get_pdf

    return get_pdf(
        html,
        options={
            "orientation": "Landscape",
            "page-size": "A4",
            "margin-top": "12mm",
            "margin-bottom": "12mm",
            "margin-left": "8mm",
            "margin-right": "8mm",
            "encoding": "UTF-8",
        }
    )


# def send_daily_digest():
#     setting = get_digest_setting()

#     if not setting:
#         frappe.logger("daily_digest").info(
#             "Daily Digest is disabled."
#         )
#         return

#     recipients = get_recipients(setting)

#     if not recipients:
#         frappe.log_error(
#             title="Daily Digest",
#             message="No active email recipients configured."
#         )
#         return

#     if not setting.company:
#         frappe.log_error(
#             title="Daily Digest",
#             message="Company is not configured."
#         )
#         return

#     to_date = getdate(nowdate())
#     from_date = getdate(add_days(to_date, -1))
#     # from_date = getdate(add_days(nowdate(), -1))
#     # to_date = from_date

#     report_rows = get_enabled_reports(setting)

#     if not report_rows:
#         frappe.log_error(
#             title="Daily Digest",
#             message="No enabled reports configured."
#         )
#         return

#     sections, errors = build_digest(
#         setting.company,
#         from_date,
#         to_date,
#         report_rows
#     )

#     if not sections:
#         frappe.log_error(
#             title="Daily Digest",
#             message="No reports could be generated."
#         )
#         return

#     context = {
#         "company": setting.company,
#         "from_date": from_date,
#         "to_date": to_date,
#         "sections": sections,
#         "errors": errors,
#         "is_pdf": True,
#     }

#     # Generate one consolidated PDF.
#     pdf_html = render_digest_html(context)
#     pdf_content = generate_digest_pdf(pdf_html)

#     pdf_filename = (
#         f"Daily_Digest_{from_date.strftime('%Y%m%d')}.pdf"
#     )

#     # Render email HTML separately.
#     context["is_pdf"] = False
#     email_html = render_digest_html(context)

#     subject = (
#         f"Daily ERPNext Business Digest - {from_date}"
#     )

#     # Generate compact email summary.


#     # Generate email summary
#     email_context = get_email_summary(
#         company,
#         to_date
#     )

#     email_context["formatted_date"] = formatdate(
#         to_date,
#         "MMMM d, yyyy"
#     )

#     # Render compact email dashboard
#     email_html = frappe.render_template(
#         "templates/emails/email_summary.html",
#         email_context
#     )

#     # Send email with PDF attachment
#     frappe.sendmail(
#         recipients=recipients,
#         subject=subject,
#         message=email_html,
#         attachments=[
#             {
#                 "fname": pdf_filename,
#                 "fcontent": pdf_content,
#             }
#         ],
#         delayed=False,
#     )

#     frappe.sendmail(
#         recipients=recipients,
#         subject=subject,

#         message=email_html,

#         attachments=[
#             {
#                 "fname": pdf_filename,
#                 "fcontent": pdf_content,
#             }
#         ],

#         delayed=False,
#     )

#     frappe.logger("daily_digest").info(
#         f"Daily Digest email submitted to {', '.join(recipients)}"
#     )

#     return {
#         "status": "Email submitted",
#         "recipients": recipients,
#         "report_count": len(sections),
#         "errors": errors,
#         "pdf_filename": pdf_filename,
#     }


def send_daily_digest():

    setting = get_digest_setting()

    if not setting:
        frappe.logger("daily_digest").info(
            "Daily Digest is disabled."
        )
        return

    recipients = get_recipients(setting)

    if not recipients:
        frappe.log_error(
            title="Daily Digest",
            message="No active email recipients configured."
        )
        return

    if not setting.company:
        frappe.log_error(
            title="Daily Digest",
            message="Company is not configured."
        )
        return

    company = setting.company

    # Report Date
    to_date = getdate(nowdate())
    from_date = getdate(add_days(to_date, -1))

    report_rows = get_enabled_reports(setting)

    if not report_rows:
        frappe.log_error(
            title="Daily Digest",
            message="No enabled reports configured."
        )
        return

    # Generate all configured reports
    sections, errors = build_digest(
        company,
        from_date,
        to_date,
        report_rows
    )

    if not sections:
        frappe.log_error(
            title="Daily Digest",
            message="No reports could be generated."
        )
        return

    # PDF Context
    context = {
        "company": company,
        "from_date": from_date,
        "to_date": to_date,
        "sections": sections,
        "errors": errors,
        "is_pdf": True,
    }

    # Generate consolidated PDF
    pdf_html = render_digest_html(context)

    pdf_content = generate_digest_pdf(pdf_html)

    pdf_filename = (
        f"Daily_Digest_{from_date.strftime('%Y%m%d')}.pdf"
    )

    # Generate compact email dashboard
    email_context = get_email_summary(
        company,
        to_date
    )

    email_context["formatted_date"] = formatdate(
        to_date,
        "MMMM d, yyyy"
    )

    # Render email summary template
    email_html = frappe.render_template(
        "templates/emails/email_summary.html",
        email_context
    )

    # Email Subject
    subject = (
        f"Daily ERPNext Business Digest - {from_date} to {to_date}"
    )

    # Send email with summary and PDF attachment
    frappe.sendmail(
        recipients=recipients,
        subject=subject,
        message=email_html,
        attachments=[
            {
                "fname": pdf_filename,
                "fcontent": pdf_content,
            }
        ],
        delayed=False,
    )

    frappe.logger("daily_digest").info(
        f"Daily Digest email submitted to {', '.join(recipients)}"
    )

    return {
        "status": "Email submitted",
        "recipients": recipients,
        "report_count": len(sections),
        "errors": errors,
        "pdf_filename": pdf_filename,
    }



@frappe.whitelist()
def send_now():
    if not frappe.has_permission("Daily Digest Setting", "write"):
        frappe.throw(
            "You are not authorized to send Daily Digest.",
            frappe.PermissionError
        )

    result = send_daily_digest()

    if not result:
        frappe.throw(
            "Daily Digest could not be generated. "
            "Please check Daily Digest Setting and Error Log."
        )

    return result


@frappe.whitelist()
def download_pdf():

    # Check user permission.
    if not frappe.has_permission(
        "Daily Digest Setting", "write"
    ):
        frappe.throw(
            "You are not authorized to download Daily Digest.",
            frappe.PermissionError
        )

    setting = get_digest_setting()

    if not setting:
        frappe.throw("Daily Digest is disabled.")

    if not setting.company:
        frappe.throw("Please configure Company.")

    # Previous day's report.
    from_date = getdate(add_days(nowdate(), -1))
    to_date = from_date

    report_rows = get_enabled_reports(setting)

    if not report_rows:
        frappe.throw("No enabled reports configured.")

    # Generate all enabled reports.
    sections, errors = build_digest(
        setting.company,
        from_date,
        to_date,
        report_rows
    )

    if not sections:
        frappe.throw(
            "No reports could be generated. "
            "Please check Error Log."
        )

    context = {
        "company": setting.company,
        "from_date": from_date,
        "to_date": to_date,
        "sections": sections,
        "errors": errors,
        "is_pdf": True,
    }

    # Generate consolidated PDF.
    pdf_html = render_digest_html(context)

    pdf_content = generate_digest_pdf(pdf_html)

    pdf_filename = (
        f"Daily_Digest_{from_date.strftime('%Y%m%d')}.pdf"
    )

    # Download PDF directly in browser.
    frappe.local.response.filename = pdf_filename
    frappe.local.response.filecontent = pdf_content
    frappe.local.response.type = "download"
    frappe.local.response.display_content_as = "attachment"
    frappe.local.response.content_type = "application/pdf"
