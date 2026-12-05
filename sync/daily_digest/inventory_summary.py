
import frappe

from frappe.utils import (
    flt,
    fmt_money,
    getdate,
    nowdate,
    add_days,
    date_diff,
)

from erpnext.stock.report.stock_ageing.stock_ageing import (
    execute as execute_stock_ageing,
)


DEAD_STOCK_DAYS = 90
AGEING_THRESHOLD = 90


def get_inventory_summary(company, from_date, to_date):

    report_date = getdate(nowdate())

    previous_date = add_days(report_date, -1)

    currency = frappe.db.get_value(
        "Company",
        company,
        "default_currency"
    )

    def money(value):
        return fmt_money(
            flt(value),
            currency=currency
        )

    # Warehouse Stock Valuation
    warehouses = get_warehouse_valuation(
        company,
        report_date,
        previous_date
    )

    opening_value = sum(
        flt(row.opening_value)
        for row in warehouses
    )

    current_value = sum(
        flt(row.current_value)
        for row in warehouses
    )

    stock_change = current_value - opening_value

    change_percentage = (
        flt(stock_change / opening_value * 100, 2)
        if opening_value > 0
        else 0
    )

    warehouse_rows = []

    for row in warehouses:

        change = (
            flt(row.current_value)
            - flt(row.opening_value)
        )

        warehouse_rows.append({
            "warehouse": row.warehouse,
            "opening_value": money(row.opening_value),
            "current_value": money(row.current_value),
            "change": money(change),
            "change_amount": change,
        })

    # Inventory Movement
    movement = get_inventory_movement(
        company,
        report_date
    )

    inward_value = sum(
        flt(row.inward_value)
        for row in movement
    )

    outward_value = sum(
        flt(row.outward_value)
        for row in movement
    )

    movement_rows = []

    for row in movement:

        movement_rows.append({
            "stock_uom": row.stock_uom,
            "inward_qty": flt(row.inward_qty, 2),
            "outward_qty": flt(row.outward_qty, 2),
            "inward_value": money(row.inward_value),
            "outward_value": money(row.outward_value),
        })

    # Dead Stock
    dead_stock = get_dead_stock(
        company,
        report_date
    )

    dead_stock_value = sum(
        flt(row.stock_value)
        for row in dead_stock
    )

    dead_stock_count = len({
        row.item_code for row in dead_stock
    })

    dead_stock_rows = []

    for row in dead_stock:

        dead_stock_rows.append({
            "item_code": row.item_code,
            "item_name": row.item_name,
            "warehouse": row.warehouse,
            "qty": flt(row.qty, 2),
            "stock_uom": row.stock_uom,
            "stock_value": money(row.stock_value),
            "last_movement": row.last_movement,
            "inactive_days": date_diff(
                report_date,
                row.last_movement
            ),
        })

    # Stock Ageing
    ageing = get_inventory_ageing(
        company,
        report_date
    )

    ageing_rows = []

    for row in ageing["rows"]:

        ageing_rows.append({
            "label": row["label"],
            "value": money(row["value"]),
            "percentage": row["percentage"],
            "color": row["color"],
        })

    aged_stock_rows = []

    for row in ageing["aged_items"]:

        aged_stock_rows.append({
            "item_code": row["item_code"],
            "item_name": row["item_name"],
            "warehouse": row["warehouse"],
            "aged_qty": flt(row["aged_qty"], 2),
            "aged_value": money(row["aged_value"]),
        })

    return {
        "title": "Inventory Summary",
        "report_type": "inventory_summary",

        "report_date": report_date,
        "currency": currency,

        "opening_value": money(opening_value),
        "current_value": money(current_value),

        "stock_change": money(stock_change),
        "stock_change_amount": stock_change,
        "change_percentage": change_percentage,

        "warehouse_rows": warehouse_rows,

        "inward_value": money(inward_value),
        "outward_value": money(outward_value),
        "movement_rows": movement_rows,

        "dead_stock_days": DEAD_STOCK_DAYS,
        "dead_stock_count": dead_stock_count,
        "dead_stock_value": money(dead_stock_value),
        "dead_stock_rows": dead_stock_rows,

        "ageing_threshold": AGEING_THRESHOLD,
        "aged_stock_count": ageing["aged_count"],
        "aged_stock_value": money(ageing["aged_value"]),
        "ageing_rows": ageing_rows,
        "aged_stock_rows": aged_stock_rows,

        "columns": [],
        "rows": [],

        "total_rows": (
            len(warehouse_rows)
            + len(dead_stock_rows)
            + len(aged_stock_rows)
        ),

        "filters": {
            "company": company,
            "report_date": report_date,
        },
    }


def get_warehouse_valuation(
    company,
    report_date,
    previous_date
):

    return frappe.db.sql("""
        SELECT
            warehouse,

            COALESCE(SUM(
                CASE
                    WHEN posting_date <= %(previous_date)s
                    THEN stock_value_difference
                    ELSE 0
                END
            ), 0) AS opening_value,

            COALESCE(
                SUM(stock_value_difference), 0
            ) AS current_value

        FROM `tabStock Ledger Entry`

        WHERE
            company = %(company)s
            AND is_cancelled = 0
            AND posting_date <= %(report_date)s

        GROUP BY warehouse

        ORDER BY warehouse

    """, {
        "company": company,
        "report_date": report_date,
        "previous_date": previous_date,
    }, as_dict=True)


def get_inventory_movement(company, report_date):

    return frappe.db.sql("""
        SELECT
            i.stock_uom,

            COALESCE(SUM(
                CASE
                    WHEN sle.actual_qty > 0
                    THEN sle.actual_qty
                    ELSE 0
                END
            ), 0) AS inward_qty,

            COALESCE(SUM(
                CASE
                    WHEN sle.actual_qty < 0
                    THEN ABS(sle.actual_qty)
                    ELSE 0
                END
            ), 0) AS outward_qty,

            COALESCE(SUM(
                CASE
                    WHEN sle.actual_qty > 0
                    THEN sle.stock_value_difference
                    ELSE 0
                END
            ), 0) AS inward_value,

            COALESCE(SUM(
                CASE
                    WHEN sle.actual_qty < 0
                    THEN -sle.stock_value_difference
                    ELSE 0
                END
            ), 0) AS outward_value

        FROM `tabStock Ledger Entry` sle

        INNER JOIN `tabItem` i
            ON i.name = sle.item_code

        WHERE
            sle.company = %(company)s
            AND sle.is_cancelled = 0
            AND sle.posting_date = %(report_date)s

        GROUP BY i.stock_uom

        ORDER BY i.stock_uom

    """, {
        "company": company,
        "report_date": report_date,
    }, as_dict=True)


def get_dead_stock(company, report_date):

    cutoff_date = add_days(
        report_date,
        -DEAD_STOCK_DAYS
    )

    return frappe.db.sql("""
        SELECT
            sle.item_code,
            i.item_name,
            i.stock_uom,
            sle.warehouse,

            SUM(sle.actual_qty) AS qty,

            SUM(
                sle.stock_value_difference
            ) AS stock_value,

            MAX(
                CASE
                    WHEN sle.actual_qty != 0
                    THEN sle.posting_date
                    ELSE NULL
                END
            ) AS last_movement

        FROM `tabStock Ledger Entry` sle

        INNER JOIN `tabItem` i
            ON i.name = sle.item_code

        WHERE
            sle.company = %(company)s
            AND sle.is_cancelled = 0
            AND sle.posting_date <= %(report_date)s

        GROUP BY
            sle.item_code,
            i.item_name,
            i.stock_uom,
            sle.warehouse

        HAVING
            qty > 0
            AND last_movement <= %(cutoff_date)s

        ORDER BY stock_value DESC

    """, {
        "company": company,
        "report_date": report_date,
        "cutoff_date": cutoff_date,
    }, as_dict=True)


# def get_inventory_ageing(company, report_date):

#     filters = frappe._dict({
#         "company": company,
#         "to_date": report_date,
#         "range1": 30,
#         "range2": 60,
#         "range3": AGEING_THRESHOLD,
#         "range4": 180,
#         "show_warehouse_wise_stock": 1,
#     })

#     result = execute_stock_ageing(filters)

#     columns = result[0]
#     data = result[1] or []

#     fieldnames = [
#         column.get("fieldname")
#         if isinstance(column, dict)
#         else None
#         for column in columns
#     ]

#     # Validate value fields instead of silently
#     # returning incorrect zero ageing balances.

#     required_fields = [
#         "range1_value",
#         "range2_value",
#         "range3_value",
#         "range4_value",
#         "range5_value",
#     ]

#     missing_fields = [
#         field for field in required_fields
#         if field not in fieldnames
#     ]

#     if missing_fields:
#         frappe.throw(
#             "Stock Ageing value fields are not available: "
#             + ", ".join(missing_fields)
#             + ". Please verify Stock Ageing report columns."
#         )

#     buckets = [
#         {
#             "label": "0-30 Days",
#             "value": 0,
#             "color": "#16a34a",
#         },
#         {
#             "label": "31-60 Days",
#             "value": 0,
#             "color": "#2563eb",
#         },
#         {
#             "label": f"61-{AGEING_THRESHOLD} Days",
#             "value": 0,
#             "color": "#eab308",
#         },
#         {
#             "label": f"{AGEING_THRESHOLD + 1}-180 Days",
#             "value": 0,
#             "color": "#f97316",
#         },
#         {
#             "label": "Above 180 Days",
#             "value": 0,
#             "color": "#dc2626",
#         },
#     ]

#     aged_items = []

#     for row in data:

#         if isinstance(row, (list, tuple)):

#             row = frappe._dict(
#                 zip(fieldnames, row)
#             )

#         else:

#             row = frappe._dict(row)

#         if not row.get("item_code"):
#             continue

#         for index in range(5):

#             buckets[index]["value"] += flt(
#                 row.get(f"range{index + 1}_value")
#             )

#         aged_qty = (
#             flt(row.get("range4"))
#             + flt(row.get("range5"))
#         )

#         aged_value = (
#             flt(row.get("range4_value"))
#             + flt(row.get("range5_value"))
#         )

#         if aged_qty > 0 or aged_value > 0:

#             aged_items.append({
#                 "item_code": row.get("item_code"),
#                 "item_name": row.get("item_name"),
#                 "warehouse": row.get("warehouse") or "",
#                 "aged_qty": aged_qty,
#                 "aged_value": aged_value,
#             })

#     total_value = sum(
#         row["value"] for row in buckets
#     )

#     for row in buckets:

#         row["percentage"] = (
#             flt(row["value"] / total_value * 100, 2)
#             if total_value > 0
#             else 0
#         )

#     aged_items.sort(
#         key=lambda row: row["aged_value"],
#         reverse=True
#     )

#     return {
#         "rows": buckets,

#         "aged_items": aged_items,

#         "aged_count": len({
#             row["item_code"]
#             for row in aged_items
#         }),

#         "aged_value": (
#             buckets[3]["value"]
#             + buckets[4]["value"]
#         ),
#     }



def get_inventory_ageing(company, report_date):

    filters = frappe._dict({
        "company": company,

        # ERPNext v16 requires date as string
        "to_date": str(getdate(report_date)),

        # ERPNext v16 ageing range format
        "range": f"30,60,{AGEING_THRESHOLD},180",

        "show_warehouse_wise_stock": 1,
    })

    result = execute_stock_ageing(filters)

    columns = result[0]
    data = result[1] or []

    fieldnames = [
        column.get("fieldname")
        if isinstance(column, dict)
        else None
        for column in columns
    ]

    # Correct ERPNext v16 fieldnames
    required_fields = [
        "range1value",
        "range2value",
        "range3value",
        "range4value",
        "range5value",
    ]

    missing_fields = [
        field for field in required_fields
        if field not in fieldnames
    ]

    if missing_fields:
        frappe.throw(
            "Stock Ageing value fields are not available: "
            + ", ".join(missing_fields)
        )

    buckets = [
        {
            "label": "0-30 Days",
            "value": 0,
            "color": "#16a34a",
        },
        {
            "label": "31-60 Days",
            "value": 0,
            "color": "#2563eb",
        },
        {
            "label": f"61-{AGEING_THRESHOLD} Days",
            "value": 0,
            "color": "#eab308",
        },
        {
            "label": f"{AGEING_THRESHOLD + 1}-180 Days",
            "value": 0,
            "color": "#f97316",
        },
        {
            "label": "Above 180 Days",
            "value": 0,
            "color": "#dc2626",
        },
    ]

    aged_items = []

    for row in data:

        if isinstance(row, (list, tuple)):

            row = frappe._dict(
                zip(fieldnames, row)
            )

        else:

            row = frappe._dict(row)

        if not row.get("item_code"):
            continue

        # Calculate stock value for each ageing range
        for index in range(5):

            buckets[index]["value"] += flt(
                row.get(f"range{index + 1}value")
            )

        # Stock above ageing threshold
        aged_qty = (
            flt(row.get("range4"))
            + flt(row.get("range5"))
        )

        aged_value = (
            flt(row.get("range4value"))
            + flt(row.get("range5value"))
        )

        if aged_qty > 0 or aged_value > 0:

            aged_items.append({
                "item_code": row.get("item_code"),

                "item_name": row.get("item_name"),

                "warehouse": row.get("warehouse") or "",

                "aged_qty": aged_qty,

                "aged_value": aged_value,
            })

    total_value = sum(
        row["value"] for row in buckets
    )

    for row in buckets:

        row["percentage"] = (
            flt(row["value"] / total_value * 100, 2)
            if total_value > 0
            else 0
        )

    aged_items.sort(
        key=lambda row: row["aged_value"],
        reverse=True
    )

    return {
        "rows": buckets,

        "aged_items": aged_items,

        "aged_count": len({
            row["item_code"]
            for row in aged_items
        }),

        "aged_value": (
            buckets[3]["value"]
            + buckets[4]["value"]
        ),
    }
