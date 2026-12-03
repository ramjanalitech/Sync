
import frappe

from frappe.utils import (
    flt,
    fmt_money,
    getdate,
    cint,
)

from erpnext.accounts.report.accounts_receivable.accounts_receivable import (
    execute as execute_accounts_receivable,
)


def get_receivables(company, from_date, to_date):

    report_date = getdate(to_date)

    currency = frappe.db.get_value(
        "Company",
        company,
        "default_currency"
    )

    # Payments received yesterday.
    payments = get_payments_received(
        company,
        report_date
    )

    # Outstanding and overdue balances.
    customers = get_customer_receivables(
        company,
        report_date
    )

    total_outstanding = sum(
        flt(row["outstanding"])
        for row in customers
    )

    total_overdue = sum(
        flt(row["overdue"])
        for row in customers
    )

    total_not_due = (
        total_outstanding - total_overdue
    )

    overdue_percentage = (
        flt(
            total_overdue / total_outstanding * 100,
            2
        )
        if total_outstanding > 0
        else 0
    )

    overdue_customers = [
        row for row in customers
        if row["overdue"] > 0
    ]

    overdue_customers.sort(
        key=lambda row: row["overdue"],
        reverse=True
    )

    def money(value):

        return fmt_money(
            flt(value),
            currency=currency
        )

    customer_rows = []

    for row in overdue_customers:

        customer_rows.append({
            "customer": row["customer"],
            "customer_name": row["customer_name"],
            "outstanding": money(row["outstanding"]),
            "not_due": money(row["not_due"]),
            "overdue": money(row["overdue"]),
            "overdue_invoices": row["overdue_invoices"],
        })

    return {
        "title": "Receivables",
        "report_type": "receivables",

        "report_date": report_date,
        "currency": currency,

        "payments_received": money(
            payments.get("received_amount")
        ),

        "payment_count": cint(
            payments.get("payment_count")
        ),

        "total_outstanding": money(total_outstanding),
        "total_overdue": money(total_overdue),
        "total_not_due": money(total_not_due),

        "overdue_percentage": overdue_percentage,

        "not_due_percentage": (
            100 - overdue_percentage
            if total_outstanding > 0
            else 0
        ),

        "customer_count": len(customers),

        "overdue_customer_count": len(
            overdue_customers
        ),

        "customer_rows": customer_rows,

        "customer_totals": {
            "outstanding": money(sum(
                row["outstanding"]
                for row in overdue_customers
            )),

            "not_due": money(sum(
                row["not_due"]
                for row in overdue_customers
            )),

            "overdue": money(total_overdue),

            "overdue_invoices": sum(
                row["overdue_invoices"]
                for row in overdue_customers
            ),
        },

        "columns": [],
        "rows": [],
        "total_rows": len(customer_rows),

        "filters": {
            "company": company,
            "report_date": report_date,
        },
    }


def get_payments_received(company, report_date):

    data = frappe.db.sql("""
        SELECT
            COUNT(name) AS payment_count,

            COALESCE(
                SUM(base_received_amount), 0
            ) AS received_amount

        FROM `tabPayment Entry`

        WHERE
            docstatus = 1
            AND company = %(company)s
            AND payment_type = 'Receive'
            AND party_type = 'Customer'
            AND posting_date = %(report_date)s

    """, {
        "company": company,
        "report_date": report_date,
    }, as_dict=True)

    return data[0]


def get_customer_receivables(company, report_date):

    filters = frappe._dict({
        "company": company,
        "report_date": report_date,

        "ageing_based_on": "Due Date",

        "range1": 30,
        "range2": 60,
        "range3": 90,
        "range4": 120,

        "show_future_payments": 0,
        "in_party_currency": 0,
        "group_by_party": 0,
    })

    result = execute_accounts_receivable(filters)

    columns = result[0]
    data = result[1]

    customers = {}

    fieldnames = [
        column.get("fieldname")
        if isinstance(column, dict)
        else None
        for column in columns
    ]

    for row in data or []:

        if isinstance(row, (list, tuple)):

            row = frappe._dict(
                zip(fieldnames, row)
            )

        else:

            row = frappe._dict(row)

        customer = row.get("party") or row.get("customer")

        if not customer:
            continue

        outstanding = flt(
            row.get("outstanding")
        )

        if not outstanding:
            continue

        due_date = row.get("due_date")

        overdue = 0

        # Only positive balances past their due date
        # are treated as overdue.
        if (
            outstanding > 0
            and due_date
            and getdate(due_date) < report_date
        ):

            overdue = outstanding

        if customer not in customers:

            customers[customer] = {
                "customer": customer,

                "customer_name": (
                    row.get("customer_name")
                    or row.get("party_name")
                    or customer
                ),

                "outstanding": 0,
                "overdue": 0,
                "not_due": 0,
                "overdue_invoices": 0,
            }

        customers[customer]["outstanding"] += outstanding

        customers[customer]["overdue"] += overdue

        if (
            overdue > 0
            and row.get("voucher_type") == "Sales Invoice"
        ):

            customers[customer]["overdue_invoices"] += 1

    for row in customers.values():

        row["not_due"] = (
            row["outstanding"] - row["overdue"]
        )

    return list(customers.values())
