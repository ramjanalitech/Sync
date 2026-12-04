
import frappe

from frappe.utils import flt, nowdate


# def get_stock_summary(company, from_date, to_date):

#     stock_items = get_stock_items(company)

#     out_of_stock = [
#         row for row in stock_items
#         if flt(row.actual_qty) <= 0
#     ]

#     reorder_items = get_reorder_items(company)

#     reorder_count = len({
#         row.item_code for row in reorder_items
#     })

#     return {
#         "title": "Stock Summary",
#         "report_type": "stock_summary",

#         "report_date": nowdate(),

#         "total_items": len(stock_items),

#         "out_of_stock_count": len(out_of_stock),

#         "reorder_count": reorder_count,

#         "reorder_row_count": len(reorder_items),

#         "out_of_stock_items": out_of_stock,

#         "reorder_items": reorder_items,

#         "columns": [],
#         "rows": [],

#         "total_rows": (
#             len(out_of_stock) + len(reorder_items)
#         ),

#         "filters": {
#             "company": company,
#         },
#     }

def get_stock_summary(company, from_date, to_date):

    stock_items = get_stock_items(company)

    out_of_stock_count = sum(
        1 for row in stock_items
        if flt(row.actual_qty) <= 0
    )

    reorder_items = get_reorder_items(company)

    reorder_count = len({
        row.item_code for row in reorder_items
    })

    return {
        "title": "Stock Summary",
        "report_type": "stock_summary",

        "report_date": nowdate(),

        "total_items": len(stock_items),

        "out_of_stock_count": out_of_stock_count,

        "reorder_count": reorder_count,

        "reorder_row_count": len(reorder_items),

        "reorder_items": reorder_items,

        "columns": [],
        "rows": [],

        "total_rows": len(reorder_items),

        "filters": {
            "company": company,
        },
    }

def get_stock_items(company):

    return frappe.db.sql("""
        SELECT
            i.name AS item_code,
            i.item_name,
            i.item_group,
            i.stock_uom,

            COALESCE(
                SUM(b.actual_qty), 0
            ) AS actual_qty

        FROM `tabItem` i

        LEFT JOIN (
            SELECT
                bin.item_code,
                bin.actual_qty

            FROM `tabBin` bin

            INNER JOIN `tabWarehouse` w
                ON w.name = bin.warehouse

            WHERE
                w.company = %(company)s
                AND w.is_group = 0

        ) b ON b.item_code = i.name

        WHERE
            i.disabled = 0
            AND i.is_stock_item = 1
            AND i.has_variants = 0

        GROUP BY
            i.name,
            i.item_name,
            i.item_group,
            i.stock_uom

        ORDER BY
            i.item_group,
            i.item_name

    """, {
        "company": company,
    }, as_dict=True)


def get_reorder_items(company):

    data = frappe.db.sql("""
        SELECT
            i.name AS item_code,
            i.item_name,
            i.item_group,
            i.stock_uom,

            ir.name AS reorder_rule,

            ir.warehouse AS request_warehouse,

            COALESCE(
                NULLIF(ir.warehouse_group, ''),
                ir.warehouse
            ) AS check_warehouse,

            ir.warehouse_reorder_level AS reorder_level,

            ir.warehouse_reorder_qty AS reorder_qty,

            ir.material_request_type,

            COALESCE(
                SUM(b.actual_qty), 0
            ) AS actual_qty,

            COALESCE(
                SUM(b.projected_qty), 0
            ) AS projected_qty

        FROM `tabItem Reorder` ir

        INNER JOIN `tabItem` i
            ON i.name = ir.parent

        INNER JOIN `tabWarehouse` target
            ON target.name = ir.warehouse

        INNER JOIN `tabWarehouse` scope
            ON scope.name = COALESCE(
                NULLIF(ir.warehouse_group, ''),
                ir.warehouse
            )

        INNER JOIN `tabWarehouse` w
            ON w.lft >= scope.lft
            AND w.rgt <= scope.rgt
            AND w.company = %(company)s
            AND w.is_group = 0

        LEFT JOIN `tabBin` b
            ON b.item_code = i.name
            AND b.warehouse = w.name

        WHERE
            i.disabled = 0
            AND i.is_stock_item = 1
            AND i.has_variants = 0
            AND target.company = %(company)s
            AND scope.company = %(company)s
            AND ir.warehouse_reorder_level > 0

        GROUP BY
            ir.name,
            i.name,
            i.item_name,
            i.item_group,
            i.stock_uom,
            ir.warehouse,
            ir.warehouse_group,
            ir.warehouse_reorder_level,
            ir.warehouse_reorder_qty,
            ir.material_request_type

        HAVING
            projected_qty <= reorder_level

        ORDER BY
            (reorder_level - projected_qty) DESC,
            i.item_name

    """, {
        "company": company,
    }, as_dict=True)

    for row in data:

        row.shortage_qty = max(
            flt(row.reorder_level)
            - flt(row.projected_qty),
            0
        )

    return data
