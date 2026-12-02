
# import frappe

# from frappe.utils import (
#     getdate,
#     get_first_day,
#     flt,
#     fmt_money,
# )


# PRODUCT_CATEGORIES = [
#     "Networking",
#     "Surveillance",
#     "IT Products",
# ]

# CUSTOMER_TYPES = [
#     "SI",
#     "Operators/ISP",
#     "Channels",
#     "Installers",
# ]


# def get_sales_summary(company, from_date, to_date):

#     report_date = getdate(to_date)
#     month_start = get_first_day(report_date)

#     currency = frappe.db.get_value(
#         "Company",
#         company,
#         "default_currency"
#     )

#     filters = {
#         "company": company,
#         "report_date": report_date,
#         "month_start": month_start,
#     }

#     summary = get_overall_sales(filters)

#     zone_rows = get_zone_wise_sales(filters)

#     category_rows = get_category_wise_sales(filters)

#     customer_rows = get_customer_type_wise_sales(filters)

#     return_rows = get_sales_returns(summary)

#     def money(value):
#         return fmt_money(
#             flt(value),
#             currency=currency
#         )

#     tables = [
#         {
#             "title": "Zone-wise Sales",
#             "columns": [
#                 "Territory",
#                 "Yesterday",
#                 "MTD",
#             ],
#             "rows": format_rows(zone_rows, currency),
#         },
#         {
#             "title": "Product Category-wise Sales",
#             "columns": [
#                 "Product Category",
#                 "Yesterday",
#                 "MTD",
#             ],
#             "rows": format_rows(category_rows, currency),
#         },
#         {
#             "title": "Customer Type-wise Sales",
#             "columns": [
#                 "Customer Type",
#                 "Yesterday",
#                 "MTD",
#             ],
#             "rows": format_rows(customer_rows, currency),
#         },
#         {
#             "title": "Sales Returns",
#             "columns": [
#                 "Particulars",
#                 "Yesterday",
#                 "MTD",
#             ],
#             "rows": format_rows(return_rows, currency),
#         },
#     ]

#     return {
#         "title": "Sales Summary",
#         "report_type": "sales_summary",

#         "report_date": report_date,
#         "month_start": month_start,
#         "currency": currency,

#         "yesterday_sales": money(
#             summary.get("yesterday_net_sales")
#         ),

#         "mtd_sales": money(
#             summary.get("mtd_net_sales")
#         ),

#         "tables": tables,

#         "columns": [],
#         "rows": [],
#         "total_rows": 0,

#         "filters": filters,
#     }


# def get_overall_sales(filters):

#     result = frappe.db.sql(
#         """
#         SELECT

#             COALESCE(SUM(
#                 CASE
#                     WHEN posting_date = %(report_date)s
#                     AND is_return = 0
#                     THEN base_net_total
#                     ELSE 0
#                 END
#             ), 0) AS yesterday_gross_sales,

#             COALESCE(SUM(
#                 CASE
#                     WHEN posting_date = %(report_date)s
#                     AND is_return = 1
#                     THEN -base_net_total
#                     ELSE 0
#                 END
#             ), 0) AS yesterday_returns,

#             COALESCE(SUM(
#                 CASE
#                     WHEN posting_date = %(report_date)s
#                     THEN base_net_total
#                     ELSE 0
#                 END
#             ), 0) AS yesterday_net_sales,

#             COALESCE(SUM(
#                 CASE
#                     WHEN is_return = 0
#                     THEN base_net_total
#                     ELSE 0
#                 END
#             ), 0) AS mtd_gross_sales,

#             COALESCE(SUM(
#                 CASE
#                     WHEN is_return = 1
#                     THEN -base_net_total
#                     ELSE 0
#                 END
#             ), 0) AS mtd_returns,

#             COALESCE(
#                 SUM(base_net_total), 0
#             ) AS mtd_net_sales

#         FROM `tabSales Invoice`

#         WHERE
#             docstatus = 1
#             AND company = %(company)s
#             AND posting_date BETWEEN
#                 %(month_start)s AND %(report_date)s
#         """,
#         filters,
#         as_dict=True,
#     )

#     return result[0]


# def get_zone_wise_sales(filters):

#     data = frappe.db.sql(
#         """
#         SELECT

#             COALESCE(
#                 NULLIF(territory, ''),
#                 'Unclassified'
#             ) AS label,

#             SUM(
#                 CASE
#                     WHEN posting_date = %(report_date)s
#                     THEN base_net_total
#                     ELSE 0
#                 END
#             ) AS yesterday,

#             SUM(base_net_total) AS mtd

#         FROM `tabSales Invoice`

#         WHERE
#             docstatus = 1
#             AND company = %(company)s
#             AND posting_date BETWEEN
#                 %(month_start)s AND %(report_date)s

#         GROUP BY
#             COALESCE(
#                 NULLIF(territory, ''),
#                 'Unclassified'
#             )

#         ORDER BY label
#         """,
#         filters,
#         as_dict=True,
#     )

#     # Fetch configured leaf territories dynamically.
#     territories = frappe.get_all(
#         "Territory",
#         filters={"is_group": 0},
#         pluck="name",
#         order_by="name asc",
#     )

#     rows = merge_configured_rows(
#         territories,
#         data
#     )

#     return add_total_row(rows)


# def get_category_wise_sales(filters):

#     data = frappe.db.sql(
#         """
#         SELECT

#             COALESCE(
#                 NULLIF(sii.item_group, ''),
#                 'Unclassified'
#             ) AS label,

#             SUM(
#                 CASE
#                     WHEN si.posting_date = %(report_date)s
#                     THEN sii.base_net_amount
#                     ELSE 0
#                 END
#             ) AS yesterday,

#             SUM(sii.base_net_amount) AS mtd

#         FROM `tabSales Invoice Item` sii

#         INNER JOIN `tabSales Invoice` si
#             ON si.name = sii.parent

#         WHERE
#             si.docstatus = 1
#             AND si.company = %(company)s
#             AND si.posting_date BETWEEN
#                 %(month_start)s AND %(report_date)s

#         GROUP BY
#             COALESCE(
#                 NULLIF(sii.item_group, ''),
#                 'Unclassified'
#             )

#         ORDER BY label
#         """,
#         filters,
#         as_dict=True,
#     )

#     category_map = get_group_mapping(
#         "Item Group",
#         PRODUCT_CATEGORIES
#     )

#     rows = aggregate_groups(
#         data,
#         PRODUCT_CATEGORIES,
#         category_map
#     )

#     return add_total_row(rows)


# def get_customer_type_wise_sales(filters):

#     data = frappe.db.sql(
#         """
#         SELECT

#             COALESCE(
#                 NULLIF(customer_group, ''),
#                 'Unclassified'
#             ) AS label,

#             SUM(
#                 CASE
#                     WHEN posting_date = %(report_date)s
#                     THEN base_net_total
#                     ELSE 0
#                 END
#             ) AS yesterday,

#             SUM(base_net_total) AS mtd

#         FROM `tabSales Invoice`

#         WHERE
#             docstatus = 1
#             AND company = %(company)s
#             AND posting_date BETWEEN
#                 %(month_start)s AND %(report_date)s

#         GROUP BY
#             COALESCE(
#                 NULLIF(customer_group, ''),
#                 'Unclassified'
#             )

#         ORDER BY label
#         """,
#         filters,
#         as_dict=True,
#     )

#     customer_map = get_group_mapping(
#         "Customer Group",
#         CUSTOMER_TYPES
#     )

#     rows = aggregate_groups(
#         data,
#         CUSTOMER_TYPES,
#         customer_map
#     )

#     return add_total_row(rows)


# def get_sales_returns(summary):

#     return [
#         {
#             "label": "Gross Sales",
#             "yesterday": flt(
#                 summary.get("yesterday_gross_sales")
#             ),
#             "mtd": flt(
#                 summary.get("mtd_gross_sales")
#             ),
#         },
#         {
#             "label": "Sales Returns",
#             "yesterday": flt(
#                 summary.get("yesterday_returns")
#             ),
#             "mtd": flt(
#                 summary.get("mtd_returns")
#             ),
#         },
#         {
#             "label": "Net Sales",
#             "yesterday": flt(
#                 summary.get("yesterday_net_sales")
#             ),
#             "mtd": flt(
#                 summary.get("mtd_net_sales")
#             ),
#             "is_total": True,
#         },
#     ]


# def get_group_mapping(doctype, configured_groups):
#     """
#     Map child Item Groups or Customer Groups
#     to their configured parent categories.
#     """

#     mapping = {}

#     for group_name in configured_groups:

#         group = frappe.db.get_value(
#             doctype,
#             group_name,
#             ["lft", "rgt"],
#             as_dict=True
#         )

#         mapping[group_name] = group_name

#         if not group:
#             continue

#         descendants = frappe.get_all(
#             doctype,
#             filters={
#                 "lft": [">", group.lft],
#                 "rgt": ["<", group.rgt],
#             },
#             pluck="name",
#         )

#         for child in descendants:
#             mapping[child] = group_name

#     return mapping


# def aggregate_groups(data, configured_groups, mapping):

#     grouped = {
#         name: {
#             "label": name,
#             "yesterday": 0,
#             "mtd": 0,
#         }
#         for name in configured_groups
#     }

#     for row in data:

#         label = row.get("label")

#         group_name = mapping.get(label)

#         if not group_name:
#             group_name = (
#                 "Unclassified"
#                 if label == "Unclassified"
#                 else "Others"
#             )

#         if group_name not in grouped:
#             grouped[group_name] = {
#                 "label": group_name,
#                 "yesterday": 0,
#                 "mtd": 0,
#             }

#         grouped[group_name]["yesterday"] += flt(
#             row.get("yesterday")
#         )

#         grouped[group_name]["mtd"] += flt(
#             row.get("mtd")
#         )

#     return list(grouped.values())


# def merge_configured_rows(configured_names, data):

#     grouped = {
#         name: {
#             "label": name,
#             "yesterday": 0,
#             "mtd": 0,
#         }
#         for name in configured_names
#     }

#     for row in data:

#         label = row.get("label")

#         grouped[label] = {
#             "label": label,
#             "yesterday": flt(row.get("yesterday")),
#             "mtd": flt(row.get("mtd")),
#         }

#     return list(grouped.values())


# def add_total_row(rows):

#     rows.append({
#         "label": "Total",

#         "yesterday": sum(
#             flt(row.get("yesterday"))
#             for row in rows
#         ),

#         "mtd": sum(
#             flt(row.get("mtd"))
#             for row in rows
#         ),

#         "is_total": True,
#     })

#     return rows


# def format_rows(rows, currency):

#     return [
#         {
#             "label": row.get("label"),

#             "yesterday": fmt_money(
#                 flt(row.get("yesterday")),
#                 currency=currency
#             ),

#             "mtd": fmt_money(
#                 flt(row.get("mtd")),
#                 currency=currency
#             ),

#             "is_total": row.get("is_total", False),
#         }
#         for row in rows
#     ]



import frappe

from frappe.utils import (
    getdate,
    get_first_day,
    flt,
    fmt_money,
)


PRODUCT_CATEGORIES = [
    "Networking",
    "Surveillance",
    "IT Products",
]

CUSTOMER_TYPES = [
    "SI",
    "Operators/ISP",
    "Channels",
    "Installers",
]


def get_sales_summary(company, from_date, to_date):

    report_date = getdate(to_date)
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

    summary = get_overall_sales(filters)

    zone_rows = get_zone_wise_sales(filters)

    category_rows = get_category_wise_sales(filters)

    customer_rows = get_customer_type_wise_sales(filters)

    return_rows = get_sales_returns(summary)

    def money(value):
        return fmt_money(
            flt(value),
            currency=currency
        )

    tables = [
        {
            "title": "Zone-wise Sales",
            "columns": [
                "Territory",
                "Yesterday",
                "MTD",
            ],
            "rows": format_rows(zone_rows, currency),
        },
        {
            "title": "Product Category-wise Sales",
            "columns": [
                "Product Category",
                "Yesterday",
                "MTD",
            ],
            "rows": format_rows(category_rows, currency),
        },
        {
            "title": "Customer Type-wise Sales",
            "columns": [
                "Customer Type",
                "Yesterday",
                "MTD",
            ],
            "rows": format_rows(customer_rows, currency),
        },
        {
            "title": "Sales Returns",
            "columns": [
                "Particulars",
                "Yesterday",
                "MTD",
            ],
            "rows": format_rows(return_rows, currency),
        },
    ]

    return {
        "title": "Sales Summary",
        "report_type": "sales_summary",

        "report_date": report_date,
        "month_start": month_start,
        "currency": currency,

        "yesterday_sales": money(
            summary.get("yesterday_net_sales")
        ),

        "mtd_sales": money(
            summary.get("mtd_net_sales")
        ),

        "tables": tables,

        "columns": [],
        "rows": [],
        "total_rows": 0,

        "filters": filters,
    }


def get_overall_sales(filters):

    result = frappe.db.sql(
        """
        SELECT

            COALESCE(SUM(
                CASE
                    WHEN posting_date = %(report_date)s
                    AND is_return = 0
                    THEN base_net_total
                    ELSE 0
                END
            ), 0) AS yesterday_gross_sales,

            COALESCE(SUM(
                CASE
                    WHEN posting_date = %(report_date)s
                    AND is_return = 1
                    THEN -base_net_total
                    ELSE 0
                END
            ), 0) AS yesterday_returns,

            COALESCE(SUM(
                CASE
                    WHEN posting_date = %(report_date)s
                    THEN base_net_total
                    ELSE 0
                END
            ), 0) AS yesterday_net_sales,

            COALESCE(SUM(
                CASE
                    WHEN is_return = 0
                    THEN base_net_total
                    ELSE 0
                END
            ), 0) AS mtd_gross_sales,

            COALESCE(SUM(
                CASE
                    WHEN is_return = 1
                    THEN -base_net_total
                    ELSE 0
                END
            ), 0) AS mtd_returns,

            COALESCE(
                SUM(base_net_total), 0
            ) AS mtd_net_sales

        FROM `tabSales Invoice`

        WHERE
            docstatus = 1
            AND company = %(company)s
            AND posting_date BETWEEN
                %(month_start)s AND %(report_date)s
        """,
        filters,
        as_dict=True,
    )

    return result[0]


def get_zone_wise_sales(filters):

    data = frappe.db.sql(
        """
        SELECT

            COALESCE(
                NULLIF(territory, ''),
                'Unclassified'
            ) AS label,

            SUM(
                CASE
                    WHEN posting_date = %(report_date)s
                    THEN base_net_total
                    ELSE 0
                END
            ) AS yesterday,

            SUM(base_net_total) AS mtd

        FROM `tabSales Invoice`

        WHERE
            docstatus = 1
            AND company = %(company)s
            AND posting_date BETWEEN
                %(month_start)s AND %(report_date)s

        GROUP BY
            COALESCE(
                NULLIF(territory, ''),
                'Unclassified'
            )

        ORDER BY label
        """,
        filters,
        as_dict=True,
    )

    # Fetch configured leaf territories dynamically.
    territories = frappe.get_all(
        "Territory",
        filters={"is_group": 0},
        pluck="name",
        order_by="name asc",
    )

    rows = merge_configured_rows(
        territories,
        data
    )

    return add_total_row(rows)


def get_category_wise_sales(filters):

    data = frappe.db.sql(
        """
        SELECT

            COALESCE(
                NULLIF(sii.item_group, ''),
                'Unclassified'
            ) AS label,

            SUM(
                CASE
                    WHEN si.posting_date = %(report_date)s
                    THEN sii.base_net_amount
                    ELSE 0
                END
            ) AS yesterday,

            SUM(sii.base_net_amount) AS mtd

        FROM `tabSales Invoice Item` sii

        INNER JOIN `tabSales Invoice` si
            ON si.name = sii.parent

        WHERE
            si.docstatus = 1
            AND si.company = %(company)s
            AND si.posting_date BETWEEN
                %(month_start)s AND %(report_date)s

        GROUP BY
            COALESCE(
                NULLIF(sii.item_group, ''),
                'Unclassified'
            )

        ORDER BY label
        """,
        filters,
        as_dict=True,
    )

    category_map = get_group_mapping(
        "Item Group",
        PRODUCT_CATEGORIES
    )

    rows = aggregate_groups(
        data,
        PRODUCT_CATEGORIES,
        category_map
    )

    return add_total_row(rows)


def get_customer_type_wise_sales(filters):

    data = frappe.db.sql(
        """
        SELECT

            COALESCE(
                NULLIF(customer_group, ''),
                'Unclassified'
            ) AS label,

            SUM(
                CASE
                    WHEN posting_date = %(report_date)s
                    THEN base_net_total
                    ELSE 0
                END
            ) AS yesterday,

            SUM(base_net_total) AS mtd

        FROM `tabSales Invoice`

        WHERE
            docstatus = 1
            AND company = %(company)s
            AND posting_date BETWEEN
                %(month_start)s AND %(report_date)s

        GROUP BY
            COALESCE(
                NULLIF(customer_group, ''),
                'Unclassified'
            )

        ORDER BY label
        """,
        filters,
        as_dict=True,
    )

    customer_map = get_group_mapping(
        "Customer Group",
        CUSTOMER_TYPES
    )

    rows = aggregate_groups(
        data,
        CUSTOMER_TYPES,
        customer_map
    )

    return add_total_row(rows)


def get_sales_returns(summary):

    return [
        {
            "label": "Gross Sales",
            "yesterday": flt(
                summary.get("yesterday_gross_sales")
            ),
            "mtd": flt(
                summary.get("mtd_gross_sales")
            ),
        },
        {
            "label": "Sales Returns",
            "yesterday": flt(
                summary.get("yesterday_returns")
            ),
            "mtd": flt(
                summary.get("mtd_returns")
            ),
        },
        {
            "label": "Net Sales",
            "yesterday": flt(
                summary.get("yesterday_net_sales")
            ),
            "mtd": flt(
                summary.get("mtd_net_sales")
            ),
            "is_total": True,
        },
    ]


def get_group_mapping(doctype, configured_groups):
    """
    Map child Item Groups or Customer Groups
    to their configured parent categories.
    """

    mapping = {}

    for group_name in configured_groups:

        group = frappe.db.get_value(
            doctype,
            group_name,
            ["lft", "rgt"],
            as_dict=True
        )

        mapping[group_name] = group_name

        if not group:
            continue

        descendants = frappe.get_all(
            doctype,
            filters={
                "lft": [">", group.lft],
                "rgt": ["<", group.rgt],
            },
            pluck="name",
        )

        for child in descendants:
            mapping[child] = group_name

    return mapping


def aggregate_groups(data, configured_groups, mapping):

    grouped = {
        name: {
            "label": name,
            "yesterday": 0,
            "mtd": 0,
        }
        for name in configured_groups
    }

    for row in data:

        label = row.get("label")

        group_name = mapping.get(label)

        if not group_name:
            group_name = (
                "Unclassified"
                if label == "Unclassified"
                else "Others"
            )

        if group_name not in grouped:
            grouped[group_name] = {
                "label": group_name,
                "yesterday": 0,
                "mtd": 0,
            }

        grouped[group_name]["yesterday"] += flt(
            row.get("yesterday")
        )

        grouped[group_name]["mtd"] += flt(
            row.get("mtd")
        )

    return list(grouped.values())


def merge_configured_rows(configured_names, data):

    grouped = {
        name: {
            "label": name,
            "yesterday": 0,
            "mtd": 0,
        }
        for name in configured_names
    }

    for row in data:

        label = row.get("label")

        grouped[label] = {
            "label": label,
            "yesterday": flt(row.get("yesterday")),
            "mtd": flt(row.get("mtd")),
        }

    return list(grouped.values())


def add_total_row(rows):

    rows.append({
        "label": "Total",

        "yesterday": sum(
            flt(row.get("yesterday"))
            for row in rows
        ),

        "mtd": sum(
            flt(row.get("mtd"))
            for row in rows
        ),

        "is_total": True,
    })

    return rows


def format_rows(rows, currency):

    return [
        {
            "label": row.get("label"),

            "yesterday": fmt_money(
                flt(row.get("yesterday")),
                currency=currency
            ),

            "mtd": fmt_money(
                flt(row.get("mtd")),
                currency=currency
            ),

            "is_total": row.get("is_total", False),
        }
        for row in rows
    ]
