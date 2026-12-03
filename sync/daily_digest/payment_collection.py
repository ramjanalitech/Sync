import frappe
from frappe.utils import flt, fmt_money


def get_payment_collection(company, from_date, to_date):

    data = frappe.db.sql("""
        SELECT
            pe.posting_date,
            pe.name AS payment_entry,
            pe.party AS customer,
            pe.party_name AS customer_name,
            si.currency,
            SUM(per.allocated_amount) AS collected_amount

        FROM `tabPayment Entry` pe

        INNER JOIN `tabPayment Entry Reference` per
            ON per.parent = pe.name

        INNER JOIN `tabSales Invoice` si
            ON si.name = per.reference_name

        WHERE
            pe.docstatus = 1
            AND pe.payment_type = 'Receive'
            AND pe.party_type = 'Customer'
            AND pe.company = %(company)s
            AND per.reference_doctype = 'Sales Invoice'
            AND pe.posting_date BETWEEN
                %(from_date)s AND %(to_date)s

        GROUP BY
            pe.posting_date,
            pe.name,
            pe.party,
            pe.party_name,
            si.currency

        ORDER BY
            pe.posting_date,
            pe.name

    """, {
        "company": company,
        "from_date": from_date,
        "to_date": to_date,
    }, as_dict=True)

    currency_totals = {}

    for row in data:

        currency = row.currency

        currency_totals[currency] = (
            currency_totals.get(currency, 0)
            + flt(row.collected_amount)
        )

        row.formatted_amount = fmt_money(
            row.collected_amount,
            currency=currency
        )

    totals = [
        {
            "currency": currency,
            "amount": fmt_money(
                amount,
                currency=currency
            ),
        }
        for currency, amount in currency_totals.items()
    ]

    payment_count = len({
        row.payment_entry for row in data
    })

    customer_count = len({
        row.customer for row in data
    })

    return {
        "title": "Payment Collection",
        "report_type": "payment_collection",

        "payment_count": payment_count,
        "customer_count": customer_count,
        "currency_totals": totals,

        "payment_rows": data,

        "columns": [],
        "rows": [],
        "total_rows": len(data),

        "filters": {
            "company": company,
            "from_date": from_date,
            "to_date": to_date,
        },
    }