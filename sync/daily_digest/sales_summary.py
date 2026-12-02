
import frappe

from frappe.utils import flt, cint, fmt_money

from sync.daily_digest.report import normalize_report_data


def get_sales_summary(company, from_date, to_date):

    currency = frappe.db.get_value(
        "Company", company, "default_currency"
    )

    data = frappe.db.sql(
        """
        SELECT
            SUM(
                CASE WHEN is_return = 0
                THEN 1 ELSE 0 END
            ) AS invoice_count,

            SUM(
                CASE WHEN is_return = 1
                THEN 1 ELSE 0 END
            ) AS return_count,

            SUM(
                CASE WHEN is_return = 0
                THEN base_net_total ELSE 0 END
            ) AS gross_sales,

            SUM(
                CASE WHEN is_return = 1
                THEN ABS(base_net_total) ELSE 0 END
            ) AS sales_return,

            SUM(base_net_total) AS net_sales,

            SUM(base_total_taxes_and_charges) AS total_tax,

            SUM(base_grand_total) AS net_invoice_value

        FROM `tabSales Invoice`

        WHERE
            docstatus = 1
            AND company = %(company)s
            AND posting_date BETWEEN %(from_date)s
                AND %(to_date)s
        """,
        {
            "company": company,
            "from_date": from_date,
            "to_date": to_date,
        },
        as_dict=True,
    )[0]

    columns = [
        {
            "label": "Particulars",
            "fieldname": "particulars",
            "fieldtype": "Data",
        },
        {
            "label": "Amount / Count",
            "fieldname": "amount",
            "fieldtype": "Data",
        },
    ]

    def money(value):
        return fmt_money(
            flt(value),
            currency=currency
        )

    rows = [
        [
            "Total Sales Invoices",
            cint(data.invoice_count)
        ],
        [
            "Total Credit Notes",
            cint(data.return_count)
        ],
        [
            "Gross Sales",
            money(data.gross_sales)
        ],
        [
            "Sales Return",
            money(data.sales_return)
        ],
        [
            "Net Sales",
            money(data.net_sales)
        ],
        [
            "Net Taxes and Charges",
            money(data.total_tax)
        ],
        [
            "Net Invoice Value",
            money(data.net_invoice_value)
        ],
    ]

    columns, rows = normalize_report_data(columns, rows)

    return {
        "title": "Sales Summary",
        "columns": columns,
        "rows": rows,
        "total_rows": len(rows),
        "filters": {
            "company": company,
            "from_date": from_date,
            "to_date": to_date,
        },
    }


def get_customer_wise_sales_summary(
    company,
    from_date,
    to_date
):

    currency = frappe.db.get_value(
        "Company", company, "default_currency"
    )

    data = frappe.db.sql(
        """
        SELECT
            customer,
            customer_name,

            SUM(
                CASE WHEN is_return = 0
                THEN 1 ELSE 0 END
            ) AS invoice_count,

            SUM(
                CASE WHEN is_return = 1
                THEN 1 ELSE 0 END
            ) AS return_count,

            SUM(
                CASE WHEN is_return = 0
                THEN base_net_total ELSE 0 END
            ) AS gross_sales,

            SUM(
                CASE WHEN is_return = 1
                THEN ABS(base_net_total) ELSE 0 END
            ) AS sales_return,

            SUM(base_net_total) AS net_sales,

            SUM(base_total_taxes_and_charges) AS total_tax,

            SUM(base_grand_total) AS net_invoice_value

        FROM `tabSales Invoice`

        WHERE
            docstatus = 1
            AND company = %(company)s
            AND posting_date BETWEEN %(from_date)s
                AND %(to_date)s

        GROUP BY
            customer,
            customer_name

        ORDER BY net_sales DESC
        """,
        {
            "company": company,
            "from_date": from_date,
            "to_date": to_date,
        },
        as_dict=True,
    )

    columns = [
        {
            "label": "Customer",
            "fieldname": "customer",
            "fieldtype": "Link",
        },
        {
            "label": "Customer Name",
            "fieldname": "customer_name",
            "fieldtype": "Data",
        },
        {
            "label": "Invoices",
            "fieldname": "invoice_count",
            "fieldtype": "Int",
        },
        {
            "label": "Credit Notes",
            "fieldname": "return_count",
            "fieldtype": "Int",
        },
        {
            "label": "Gross Sales",
            "fieldname": "gross_sales",
            "fieldtype": "Currency",
        },
        {
            "label": "Sales Return",
            "fieldname": "sales_return",
            "fieldtype": "Currency",
        },
        {
            "label": "Net Sales",
            "fieldname": "net_sales",
            "fieldtype": "Currency",
        },
        {
            "label": "Net Taxes and Charges",
            "fieldname": "total_tax",
            "fieldtype": "Currency",
        },
        {
            "label": "Net Invoice Value",
            "fieldname": "net_invoice_value",
            "fieldtype": "Currency",
        },
    ]

    total_fields = [
        "invoice_count",
        "return_count",
        "gross_sales",
        "sales_return",
        "net_sales",
        "total_tax",
        "net_invoice_value",
    ]

    totals = {
        field: sum(
            flt(row.get(field)) for row in data
        )
        for field in total_fields
    }

    total_customers = len(data)

    if data:
        data.append({
            "customer": "",
            "customer_name": "Total",
            **totals,
        })

    # Format amounts for HTML email and PDF.
    for row in data:

        row["invoice_count"] = cint(
            row.get("invoice_count")
        )

        row["return_count"] = cint(
            row.get("return_count")
        )

        for field in [
            "gross_sales",
            "sales_return",
            "net_sales",
            "total_tax",
            "net_invoice_value",
        ]:
            row[field] = fmt_money(
                flt(row.get(field)),
                currency=currency
            )

    columns, rows = normalize_report_data(
        columns,
        data
    )

    return {
        "title": "Customer-wise Sales Summary",
        "columns": columns,
        "rows": rows,
        "total_rows": total_customers,
        "filters": {
            "company": company,
            "from_date": from_date,
            "to_date": to_date,
        },
    }
