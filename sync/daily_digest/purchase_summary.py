
import frappe

from frappe.utils import (
    flt,
    cint,
    fmt_money,
    getdate,
    get_first_day,
    nowdate,
)


def get_purchase_summary(company, from_date, to_date):

    # Today's purchases as requested.
    report_date = getdate(nowdate())

    month_start = get_first_day(report_date)

    currency = frappe.db.get_value(
        "Company",
        company,
        "default_currency"
    )

    filters = {
        "company": company,
        "report_date": report_date,
        "month_start": month_start,
    }

    summary = get_purchase_totals(filters)

    pending_orders = get_pending_purchase_orders(
        company
    )

    pending_po_count = len(pending_orders)

    pending_po_value = sum(
        flt(row.pending_value)
        for row in pending_orders
    )

    def money(value):

        return fmt_money(
            flt(value),
            currency=currency
        )

    purchase_rows = [

        {
            "label": "Purchase Invoices",
            "today": cint(summary.today_invoice_count),
            "mtd": cint(summary.mtd_invoice_count),
        },

        {
            "label": "Gross Purchases",
            "today": money(summary.today_gross_purchase),
            "mtd": money(summary.mtd_gross_purchase),
        },

        {
            "label": "Purchase Returns",
            "today": money(summary.today_returns),
            "mtd": money(summary.mtd_returns),
        },

        {
            "label": "Net Purchases",
            "today": money(summary.today_net_purchase),
            "mtd": money(summary.mtd_net_purchase),
            "is_total": True,
        },

    ]

    supplier_summary = {}

    for row in pending_orders:

        supplier = row.supplier

        if supplier not in supplier_summary:

            supplier_summary[supplier] = {
                "supplier": supplier,
                "supplier_name": (
                    row.supplier_name or supplier
                ),
                "po_count": 0,
                "pending_value": 0,
            }

        supplier_summary[supplier]["po_count"] += 1

        supplier_summary[supplier]["pending_value"] += flt(
            row.pending_value
        )

    supplier_rows = sorted(
        supplier_summary.values(),
        key=lambda row: row["pending_value"],
        reverse=True
    )

    for row in supplier_rows:

        row["pending_value"] = money(
            row["pending_value"]
        )

    for row in pending_orders:

        row.order_value = money(
            row.order_value
        )

        row.pending_value = money(
            row.pending_value
        )

    return {
        "title": "Purchase Summary",
        "report_type": "purchase_summary",

        "report_date": report_date,
        "month_start": month_start,
        "currency": currency,

        "today_purchase": money(
            summary.today_net_purchase
        ),

        "mtd_purchase": money(
            summary.mtd_net_purchase
        ),

        "pending_po_count": pending_po_count,

        "pending_po_value": money(
            pending_po_value
        ),

        "purchase_rows": purchase_rows,

        "supplier_rows": supplier_rows,

        "pending_orders": pending_orders,

        "columns": [],
        "rows": [],

        "total_rows": pending_po_count,

        "filters": filters,
    }


def get_purchase_totals(filters):

    data = frappe.db.sql("""
        SELECT

            COALESCE(SUM(
                CASE
                    WHEN posting_date = %(report_date)s
                    AND is_return = 0
                    THEN 1
                    ELSE 0
                END
            ), 0) AS today_invoice_count,

            COALESCE(SUM(
                CASE
                    WHEN is_return = 0
                    THEN 1
                    ELSE 0
                END
            ), 0) AS mtd_invoice_count,

            COALESCE(SUM(
                CASE
                    WHEN posting_date = %(report_date)s
                    AND is_return = 0
                    THEN base_net_total
                    ELSE 0
                END
            ), 0) AS today_gross_purchase,

            COALESCE(SUM(
                CASE
                    WHEN posting_date = %(report_date)s
                    AND is_return = 1
                    THEN -base_net_total
                    ELSE 0
                END
            ), 0) AS today_returns,

            COALESCE(SUM(
                CASE
                    WHEN posting_date = %(report_date)s
                    THEN base_net_total
                    ELSE 0
                END
            ), 0) AS today_net_purchase,

            COALESCE(SUM(
                CASE
                    WHEN is_return = 0
                    THEN base_net_total
                    ELSE 0
                END
            ), 0) AS mtd_gross_purchase,

            COALESCE(SUM(
                CASE
                    WHEN is_return = 1
                    THEN -base_net_total
                    ELSE 0
                END
            ), 0) AS mtd_returns,

            COALESCE(
                SUM(base_net_total), 0
            ) AS mtd_net_purchase

        FROM `tabPurchase Invoice`

        WHERE
            docstatus = 1
            AND company = %(company)s
            AND posting_date BETWEEN
                %(month_start)s AND %(report_date)s

    """, filters, as_dict=True)

    return data[0]


def get_pending_purchase_orders(company):

    return frappe.db.sql("""
        SELECT

            po.name AS purchase_order,

            po.transaction_date,

            po.schedule_date,

            po.supplier,

            po.supplier_name,

            po.status,

            po.per_received,

            po.base_net_total AS order_value,

            SUM(
                CASE

                    WHEN poi.qty > 0

                    THEN (
                        GREATEST(
                            poi.qty
                            - COALESCE(poi.received_qty, 0),
                            0
                        )
                        / poi.qty
                    ) * poi.base_net_amount

                    ELSE 0

                END

            ) AS pending_value

        FROM `tabPurchase Order` po

        INNER JOIN `tabPurchase Order Item` poi
            ON poi.parent = po.name

        WHERE

            po.docstatus = 1

            AND po.company = %(company)s

            AND po.status NOT IN (
                'Closed',
                'Completed',
                'Cancelled',
                'On Hold'
            )

            AND po.transaction_date <= %(report_date)s

        GROUP BY

            po.name,
            po.transaction_date,
            po.schedule_date,
            po.supplier,
            po.supplier_name,
            po.status,
            po.per_received,
            po.base_net_total

        HAVING SUM(
            GREATEST(
                poi.qty - COALESCE(poi.received_qty, 0),
                0
            )
        ) > 0

        ORDER BY
            pending_value DESC,
            po.transaction_date

    """, {
        "company": company,
        "report_date": nowdate(),
    }, as_dict=True)
