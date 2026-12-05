
import frappe

from urllib.parse import urlencode, quote

from frappe.utils import (
    flt,
    fmt_money,
    getdate,
    add_days,
    get_url,
)

from erpnext.accounts.report.accounts_receivable_summary.accounts_receivable_summary import (
    execute as execute_receivables,
)

from erpnext.accounts.report.accounts_payable_summary.accounts_payable_summary import (
    execute as execute_payables,
)


def get_email_summary(company, report_date):

    report_date = getdate(report_date)

    previous_date = add_days(report_date, -1)

    currency = frappe.db.get_value(
        "Company",
        company,
        "default_currency"
    )

    # Bank Balance
    bank = get_bank_balance(
        company, report_date, "Asset"
    )

    previous_bank = get_bank_balance(
        company, previous_date, "Asset"
    )

    # Bank Credit Balance
    credit = get_bank_balance(
        company, report_date, "Liability"
    )

    previous_credit = get_bank_balance(
        company, previous_date, "Liability"
    )

    # Accounts Receivable
    receivable, customer_count = get_outstanding(
        company, report_date, "Receivable"
    )

    previous_receivable, _ = get_outstanding(
        company, previous_date, "Receivable"
    )

    # Accounts Payable
    payable, supplier_count = get_outstanding(
        company, report_date, "Payable"
    )

    previous_payable, _ = get_outstanding(
        company, previous_date, "Payable"
    )

    # Daily Sales Invoice
    sales = get_invoice_total(
        "Sales Invoice",
        company,
        report_date
    )

    # Daily Purchase Invoice
    purchase = get_invoice_total(
        "Purchase Invoice",
        company,
        report_date
    )

    def make_card(
        label,
        value,
        url,
        color,
        background,
        previous_value=None,
        count=None
    ):

        change = None

        if previous_value is not None and previous_value != 0:

            change = flt(
                (value - previous_value)
                / abs(previous_value) * 100,
                2
            )

        return {
            "label": label,
            "value": fmt_money(
                value,
                currency=currency
            ),
            "url": url,
            "color": color,
            "background": background,
            "count": count,
            "change": (
                f"{change:+.2f}%"
                if change is not None
                else None
            ),
        }

    cards = [

        make_card(
            "Bank Balance",
            bank,
            get_report_url(
                "Account Balance",
                company,
                report_date,
                {
                    "root_type": "Asset",
                    "account_type": "Bank",
                }
            ),
            "#166534",
            "#f0fdf4",
            previous_bank
        ),

        make_card(
            "Bank Credit Balance",
            credit,
            get_report_url(
                "Account Balance",
                company,
                report_date,
                {
                    "root_type": "Liability",
                    "account_type": "Bank",
                }
            ),
            "#1d4ed8",
            "#eff6ff",
            previous_credit
        ),

        make_card(
            "Receivables",
            receivable,
            get_report_url(
                "Accounts Receivable",
                company,
                report_date
            ),
            "#c2410c",
            "#fff7ed",
            previous_receivable,
            customer_count
        ),

        make_card(
            "Payables",
            payable,
            get_report_url(
                "Accounts Payable",
                company,
                report_date
            ),
            "#b91c1c",
            "#fef2f2",
            previous_payable,
            supplier_count
        ),

        make_card(
            "New Sales Invoice",
            sales,
            get_invoice_url(
                "sales-invoice",
                company,
                report_date
            ),
            "#0f766e",
            "#f0fdfa"
        ),

        make_card(
            "New Purchase Invoice",
            purchase,
            get_invoice_url(
                "purchase-invoice",
                company,
                report_date
            ),
            "#7e22ce",
            "#faf5ff"
        ),
    ]

    return {
        "company": company,
        "report_date": report_date,
        "currency": currency,
        "cards": cards,
    }


def get_bank_balance(company, report_date, root_type):

    result = frappe.db.sql("""
        SELECT
            COALESCE(
                SUM(gle.debit - gle.credit), 0
            ) AS balance

        FROM `tabGL Entry` gle

        INNER JOIN `tabAccount` acc
            ON acc.name = gle.account

        WHERE
            gle.company = %(company)s
            AND acc.company = %(company)s
            AND gle.is_cancelled = 0
            AND gle.posting_date <= %(report_date)s
            AND acc.account_type = 'Bank'
            AND acc.root_type = %(root_type)s
            AND acc.is_group = 0

    """, {
        "company": company,
        "report_date": report_date,
        "root_type": root_type,
    })

    balance = flt(result[0][0])

    if root_type == "Liability":
        balance = -balance

    return balance


def get_outstanding(company, report_date, account_type):

    filters = frappe._dict({
        "company": company,
        "report_date": str(report_date),
        "ageing_based_on": "Due Date",
        "age_as_on": "Report Date",
        "range": "30,60,90,120",
        "in_party_currency": 0,
        "show_future_payments": 0,
        "show_gl_balance": 0,
        "group_by_party": 0,
    })

    if account_type == "Receivable":

        columns, rows = execute_receivables(filters)

    else:

        columns, rows = execute_payables(filters)

    outstanding = 0

    parties = set()

    for row in rows or []:

        if not row.get("party"):
            continue

        amount = flt(row.get("outstanding"))

        outstanding += amount

        if amount != 0:
            parties.add(row.get("party"))

    return outstanding, len(parties)


def get_invoice_total(doctype, company, report_date):

    if doctype not in (
        "Sales Invoice",
        "Purchase Invoice"
    ):
        frappe.throw("Invalid Invoice DocType.")

    result = frappe.db.sql(f"""
        SELECT
            COALESCE(SUM(base_grand_total), 0)

        FROM `tab{doctype}`

        WHERE
            docstatus = 1
            AND company = %(company)s
            AND posting_date = %(report_date)s
            AND is_return = 0

    """, {
        "company": company,
        "report_date": report_date,
    })

    return flt(result[0][0])


def get_report_url(
    report_name,
    company,
    report_date,
    extra_filters=None
):

    filters = {
        "company": company,
        "report_date": str(report_date),
    }

    filters.update(extra_filters or {})

    return (
        get_url().rstrip("/")
        + "/desk/query-report/"
        + quote(report_name, safe="")
        + "?"
        + urlencode(filters)
    )


def get_invoice_url(
    route,
    company,
    report_date
):

    filters = {
        "company": company,
        "posting_date": str(report_date),
        "docstatus": 1,
        "is_return": 0,
    }

    return (
        get_url().rstrip("/")
        + "/desk/"
        + route
        + "/view/report?"
        + urlencode(filters)
    )
