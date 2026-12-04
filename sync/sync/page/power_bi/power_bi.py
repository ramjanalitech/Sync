# Copyright (c) 2026, RamjanAli Lal and contributors
# For license information, please see license.txt

"""Data for the Power-BI style report page (/app/power-bi).

Uses the same shop / period filters, settings and building blocks as the
Business Dashboard. Each report page is returned as a list of KPI cards and a
list of visuals ({type, title, span, height, data}); the page script draws them.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, cint, date_diff, flt, getdate

from sync.sync.page.business_dashboard.business_dashboard import (
	NON_OPERATING_EXPENSE_TYPES,
	ROLES,
	Context,
	bucket_values,
	cash_bank_balance,
	daily_totals,
	low_stock_items,
	out_of_stock_items,
	outstanding,
	outstanding_total,
	payment_mode_totals,
	pct_change,
	sales_total,
	selling_price_list,
	stock_items,
	top_n_with_other,
)

PAGES = ("summary", "sales", "products", "finance", "customers")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@frappe.whitelist()
def get_report(page="summary", shop=None, period="this_month", from_date=None, to_date=None):
	frappe.only_for(ROLES)
	if page not in PAGES:
		frappe.throw(_("Unknown report page: {0}").format(page))
	if shop and not frappe.db.exists("Branch", shop):
		frappe.throw(_("Shop {0} does not exist").format(shop))

	ctx = Context(shop or None, period, from_date, to_date)
	data = globals()[f"_{page}"](ctx)
	unit = bucket_values(ctx.from_date, ctx.to_date, {})["unit"]
	data["meta"] = {
		"company": ctx.company,
		"as_of": str(ctx.today),
		"period": ctx.period,
		"from_date": str(ctx.from_date),
		"to_date": str(ctx.to_date),
		"prev_from": str(ctx.prev_from),
		"prev_to": str(ctx.prev_to),
		"unit": unit,
		"stock_note": ctx.stock_note,
	}
	return data


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def kpi(label, value, prev=None, fmt="money", spark=None, good="up", sub=None):
	"""A KPI card. `good` says which direction of change is good ("up"/"down"/None)."""
	return {
		"label": label,
		"value": value,
		"prev": prev,
		"change": pct_change(flt(value), flt(prev)) if prev is not None else None,
		"fmt": fmt,
		"spark": spark,
		"good": good,
		"sub": sub,
	}


def visual(vtype, title, data, span=4, height=300, fmt="money", note=None, period=True):
	return {
		"type": vtype,
		"title": title,
		"data": data,
		"span": span,
		"height": height,
		"fmt": fmt,
		"note": note,
		"period": period,
	}


def series(ctx, daily, prev=False):
	"""Bucket a {date: value} dict over the current range, or over the previous
	range aligned to the current range's bucket count."""
	if not prev:
		return bucket_values(ctx.from_date, ctx.to_date, daily)["values"]
	n = len(bucket_values(ctx.from_date, ctx.to_date, {})["values"])
	values = bucket_values(ctx.prev_from, ctx.prev_to, daily)["values"][:n]
	return values + [0.0] * (n - len(values))


def labels(ctx):
	return bucket_values(ctx.from_date, ctx.to_date, {})["labels"]


def daily_profit(ctx, f, t):
	"""{date: (sales, cost)} from invoice lines."""
	rows = ctx.sql(
		f"""select si.posting_date day, sum(sii.base_net_amount) sales,
			sum(sii.incoming_rate * sii.stock_qty) cost
		from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where {ctx.doc_cond('si')} and si.posting_date between %(f)s and %(t)s
		group by si.posting_date""",
		{"f": f, "t": t},
	)
	return {r.day: (flt(r.sales), flt(r.cost)) for r in rows}


def daily_invoice_count(ctx):
	rows = ctx.sql(
		f"""select si.posting_date day, count(*) n from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.is_return = 0
			and si.posting_date between %(from_date)s and %(to_date)s
		group by si.posting_date"""
	)
	return {r.day: cint(r.n) for r in rows}


def gl_cond(ctx):
	cond = "gle.company = %(company)s and gle.is_cancelled = 0"
	if ctx.shop:
		cond += " and gle.branch = %(shop)s"
	return cond


def daily_expenses(ctx, f, t):
	rows = ctx.sql(
		f"""select gle.posting_date day, sum(gle.debit - gle.credit) amount
		from `tabGL Entry` gle
		join `tabAccount` acc on acc.name = gle.account
		where {gl_cond(ctx)} and acc.root_type = 'Expense'
			and coalesce(acc.account_type, '') not in %(skip)s
			and gle.posting_date between %(f)s and %(t)s
		group by gle.posting_date""",
		{"f": f, "t": t, "skip": NON_OPERATING_EXPENSE_TYPES},
	)
	return {r.day: flt(r.amount) for r in rows}


def units_sold(ctx, f, t):
	return ctx.scalar(
		f"""select sum(sii.stock_qty) from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where {ctx.doc_cond('si')} and si.posting_date between %(f)s and %(t)s""",
		{"f": f, "t": t},
	)


def group_totals(ctx, field, limit=None):
	"""Net sales in the period grouped by a Sales Invoice field."""
	rows = ctx.sql(
		f"""select si.{field} label, sum(si.base_net_total) value
		from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s
		group by si.{field}"""
	)
	return top_n_with_other(rows, limit) if limit else rows


def item_lines(ctx, group_by, order="revenue desc", limit=None, extra_select=""):
	"""Revenue, cost, quantity and invoices per item / item group in the period."""
	lim = f"limit {cint(limit)}" if limit else ""
	return ctx.sql(
		f"""select {group_by} label, sum(sii.base_net_amount) revenue,
			sum(sii.incoming_rate * sii.stock_qty) cost, sum(sii.stock_qty) qty,
			count(distinct si.name) invoices {extra_select}
		from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s
		group by {group_by}
		having revenue > 0
		order by {order} {lim}"""
	)


def margin(sales, cost):
	return round((sales - cost) / sales * 100, 1) if sales else None


def ageing(ctx, doctype):
	buckets = [0.0, 0.0, 0.0, 0.0]
	for r in ctx.sql(
		f"""select d.posting_date, {outstanding('d')} amount
		from `tab{doctype}` d
		where {ctx.doc_cond('d')} and d.outstanding_amount > 0"""
	):
		age = date_diff(ctx.today, r.posting_date)
		buckets[0 if age <= 30 else 1 if age <= 60 else 2 if age <= 90 else 3] += flt(r.amount)
	return buckets


def expenses_total(ctx, f, t):
	return sum(daily_expenses(ctx, f, t).values())


# ---------------------------------------------------------------------------
# Report pages
# ---------------------------------------------------------------------------


def _summary(ctx):
	cur_sales = daily_totals(ctx, "Sales Invoice")
	prev_sales_daily = daily_totals(ctx, "Sales Invoice", ctx.prev_from, ctx.prev_to)
	revenue, invoices = sales_total(ctx, ctx.from_date, ctx.to_date)
	prev_revenue, prev_invoices = sales_total(ctx, ctx.prev_from, ctx.prev_to)

	profit_daily = daily_profit(ctx, ctx.from_date, ctx.to_date)
	sales_lines = sum(v[0] for v in profit_daily.values())
	cogs = sum(v[1] for v in profit_daily.values())
	prev_profit = daily_profit(ctx, ctx.prev_from, ctx.prev_to)
	prev_gp = sum(v[0] - v[1] for v in prev_profit.values())
	prev_lines = sum(v[0] for v in prev_profit.values())
	gp = sales_lines - cogs

	exp_daily = daily_expenses(ctx, ctx.from_date, ctx.to_date)
	expenses = sum(exp_daily.values())
	prev_expenses = expenses_total(ctx, ctx.prev_from, ctx.prev_to)

	gp_spark = series(ctx, {d: v[0] - v[1] for d, v in profit_daily.items()})
	margin_spark = []
	sales_b = series(ctx, {d: v[0] for d, v in profit_daily.items()})
	cost_b = series(ctx, {d: v[1] for d, v in profit_daily.items()})
	for s, c in zip(sales_b, cost_b):
		margin_spark.append(margin(s, c) or 0)
	inv_daily = daily_invoice_count(ctx)
	net_spark = [g - e for g, e in zip(gp_spark, series(ctx, exp_daily))]

	cur_margin = margin(sales_lines, cogs)
	prev_margin = margin(prev_lines, prev_lines - prev_gp) if prev_lines else None

	target = flt(ctx.settings.monthly_sales_target)
	month_sales, _inv = sales_total(ctx, ctx.month_start, ctx.today)

	top_items = item_lines(ctx, "sii.item_name", limit=10)
	purchases = daily_totals(ctx, "Purchase Invoice")

	return {
		"kpis": [
			kpi(_("Revenue"), revenue, prev_revenue, spark=series(ctx, cur_sales)),
			kpi(_("Gross Profit"), gp, prev_gp, spark=gp_spark),
			kpi(_("Gross Margin %"), cur_margin, prev_margin, fmt="pct", spark=margin_spark),
			kpi(_("Invoices"), invoices, prev_invoices, fmt="num", spark=series(ctx, inv_daily)),
			kpi(
				_("Avg Bill Value"),
				revenue / invoices if invoices else 0,
				prev_revenue / prev_invoices if prev_invoices else None,
			),
			kpi(_("Net Profit"), gp - expenses, prev_gp - prev_expenses, spark=net_spark),
		],
		"visuals": [
			visual(
				"line",
				_("Revenue trend vs previous period"),
				{
					"labels": labels(ctx),
					"series": [
						{"name": _("This period"), "values": series(ctx, cur_sales), "area": True},
						{"name": _("Previous period"), "values": series(ctx, prev_sales_daily, prev=True), "dashed": True},
					],
				},
				span=8,
			),
			visual(
				"gauge",
				_("Monthly sales target"),
				{"value": month_sales, "target": target, "label": _("This month")},
				span=4,
				period=False,
			),
			visual("donut", _("Revenue by category"), group_items(ctx), span=4),
			visual("bar", _("Revenue by shop"), group_totals(ctx, "branch", 6), span=4),
			visual(
				"waterfall",
				_("Profit & loss bridge"),
				[
					{"label": _("Revenue"), "value": sales_lines, "kind": "total"},
					{"label": _("Cost of goods"), "value": -cogs},
					{"label": _("Gross profit"), "value": gp, "kind": "total"},
					{"label": _("Expenses"), "value": -expenses},
					{"label": _("Net profit"), "value": gp - expenses, "kind": "total"},
				],
				span=4,
			),
			visual(
				"bar",
				_("Top 10 items by revenue"),
				[{"label": r.label, "value": flt(r.revenue)} for r in top_items],
				span=6,
				height=340,
			),
			visual(
				"column",
				_("Sales vs purchases"),
				{
					"labels": labels(ctx),
					"series": [
						{"name": _("Sales"), "values": series(ctx, cur_sales)},
						{"name": _("Purchases"), "values": series(ctx, purchases)},
					],
				},
				span=6,
				height=340,
			),
		],
	}


def group_items(ctx, limit=6):
	rows = item_lines(ctx, "sii.item_group")
	return top_n_with_other([{"label": r.label, "value": flt(r.revenue)} for r in rows], limit)


def _sales(ctx):
	cur_sales = daily_totals(ctx, "Sales Invoice")
	revenue, invoices = sales_total(ctx, ctx.from_date, ctx.to_date)
	prev_revenue, prev_invoices = sales_total(ctx, ctx.prev_from, ctx.prev_to)
	units = units_sold(ctx, ctx.from_date, ctx.to_date)
	prev_units = units_sold(ctx, ctx.prev_from, ctx.prev_to)
	inv_daily = daily_invoice_count(ctx)

	def returns_discounts(f, t):
		row = ctx.sql(
			f"""select coalesce(-sum(case when si.is_return = 1 then si.base_net_total else 0 end), 0) returns,
				coalesce(sum(case when si.is_return = 0 then si.base_discount_amount else 0 end), 0) discount
			from `tabSales Invoice` si
			where {ctx.doc_cond('si')} and si.posting_date between %(f)s and %(t)s""",
			{"f": f, "t": t},
		)[0]
		return flt(row.returns), flt(row.discount)

	returns, discount = returns_discounts(ctx.from_date, ctx.to_date)
	prev_returns, prev_discount = returns_discounts(ctx.prev_from, ctx.prev_to)

	# Weekday x hour heatmap of net sales.
	heat = [[0.0] * 24 for _i in range(7)]
	for r in ctx.sql(
		f"""select weekday(si.posting_date) wd, hour(si.posting_time) hr, sum(si.base_net_total) value
		from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s
		group by wd, hr"""
	):
		if r.wd is not None and r.hr is not None:
			heat[cint(r.wd)][cint(r.hr)] += flt(r.value)
	used_hours = [h for h in range(24) if any(heat[d][h] for d in range(7))]
	h_from, h_to = (min(used_hours), max(used_hours)) if used_hours else (9, 21)

	# Pareto of items by revenue.
	items = item_lines(ctx, "sii.item_name", limit=15)
	total_items_rev = ctx.scalar(
		f"""select sum(sii.base_net_amount) from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s"""
	)
	cum, pareto_cum = 0.0, []
	for r in items:
		cum += flt(r.revenue)
		pareto_cum.append(round(cum / total_items_rev * 100, 1) if total_items_rev else 0)

	# Weekday average over the range.
	wd_total, wd_count = [0.0] * 7, [0] * 7
	for i in range(date_diff(ctx.to_date, ctx.from_date) + 1):
		d = getdate(add_days(ctx.from_date, i))
		wd_total[d.weekday()] += cur_sales.get(d, 0.0)
		wd_count[d.weekday()] += 1

	categories = item_lines(ctx, "sii.item_group")
	cat_total = sum(flt(r.revenue) for r in categories) or 1
	matrix_rows = [
		{
			"label": r.label,
			"revenue": flt(r.revenue),
			"qty": flt(r.qty),
			"invoices": cint(r.invoices),
			"profit": flt(r.revenue) - flt(r.cost),
			"margin": margin(flt(r.revenue), flt(r.cost)),
			"share": round(flt(r.revenue) / cat_total * 100, 1),
		}
		for r in categories
	]

	top_customers = ctx.sql(
		f"""select si.customer_name label, sum(si.base_net_total) value
		from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s
		group by si.customer, si.customer_name having value > 0
		order by value desc limit 10"""
	)

	return {
		"kpis": [
			kpi(_("Revenue"), revenue, prev_revenue, spark=series(ctx, cur_sales)),
			kpi(_("Invoices"), invoices, prev_invoices, fmt="num", spark=series(ctx, inv_daily)),
			kpi(_("Units Sold"), units, prev_units, fmt="num"),
			kpi(
				_("Avg Bill Value"),
				revenue / invoices if invoices else 0,
				prev_revenue / prev_invoices if prev_invoices else None,
			),
			kpi(_("Returns"), returns, prev_returns, good="down"),
			kpi(_("Bill Discounts"), discount, prev_discount, good="down"),
		],
		"visuals": [
			visual(
				"combo",
				_("Revenue and invoice count"),
				{
					"labels": labels(ctx),
					"columns": {"name": _("Revenue"), "values": series(ctx, cur_sales)},
					"line": {"name": _("Invoices"), "values": series(ctx, inv_daily), "fmt": "num"},
				},
				span=8,
			),
			visual("donut", _("Payment modes"), top_n_with_other(payment_mode_totals(ctx), 5), span=4),
			visual(
				"treemap",
				_("Revenue by category"),
				[{"label": r.label, "value": flt(r.revenue)} for r in categories][:16],
				span=6,
				height=320,
			),
			visual(
				"heatmap",
				_("Sales heatmap · weekday × hour"),
				{
					"rows": list(WEEKDAYS),
					"cols": [f"{h:02d}" for h in range(h_from, h_to + 1)],
					"values": [row[h_from : h_to + 1] for row in heat],
				},
				span=6,
				height=320,
			),
			visual(
				"pareto",
				_("Top 15 items · Pareto"),
				{
					"labels": [r.label for r in items],
					"values": [flt(r.revenue) for r in items],
					"cumulative": pareto_cum,
				},
				span=8,
				height=340,
			),
			visual("donut", _("Revenue by territory"), group_totals(ctx, "territory", 5), span=4, height=340),
			visual(
				"bar",
				_("Top 10 customers"),
				[{"label": r.label, "value": flt(r.value)} for r in top_customers],
				span=4,
				height=340,
			),
			visual("donut", _("Revenue by customer group"), group_totals(ctx, "customer_group", 5), span=4, height=340),
			visual(
				"column",
				_("Average sales by weekday"),
				{
					"labels": list(WEEKDAYS),
					"series": [
						{
							"name": _("Average sales"),
							"values": [round(t / c, 2) if c else 0 for t, c in zip(wd_total, wd_count)],
						}
					],
				},
				span=4,
				height=340,
			),
			visual(
				"matrix",
				_("Category performance"),
				{
					"columns": [
						{"key": "label", "label": _("Category")},
						{"key": "revenue", "label": _("Revenue"), "fmt": "money", "style": "bar"},
						{"key": "share", "label": _("Share %"), "fmt": "pct"},
						{"key": "qty", "label": _("Units"), "fmt": "num"},
						{"key": "invoices", "label": _("Invoices"), "fmt": "num"},
						{"key": "profit", "label": _("Gross profit"), "fmt": "money", "style": "bar"},
						{"key": "margin", "label": _("Margin %"), "fmt": "pct", "style": "scale"},
					],
					"rows": matrix_rows,
					"total": True,
				},
				span=12,
				height=None,
			),
		],
	}


def _products(ctx):
	stock = stock_items(ctx)
	in_stock = [r for r in stock if r.qty > 0]
	stock_value = sum(r.value for r in in_stock)
	low = low_stock_items(ctx)
	oos = out_of_stock_items(ctx)
	dead = [r for r in in_stock if r.days_unsold is not None and r.days_unsold >= ctx.dead_days]

	retail_value = None
	if (price_list := selling_price_list()) and in_stock:
		prices = dict(
			frappe.db.sql(
				"""select item_code, max(price_list_rate) from `tabItem Price`
				where price_list = %s and selling = 1 and item_code in %s
				group by item_code""",
				(price_list, tuple(r.item_code for r in in_stock)),
			)
		)
		retail_value = sum(r.qty * flt(prices.get(r.item_code)) for r in in_stock)

	by_warehouse = ctx.sql(
		f"""select b.warehouse label, sum(b.stock_value) value
		from `tabBin` b join `tabWarehouse` w on w.name = b.warehouse
		where w.company = %(company)s {ctx.wh_cond('b.warehouse')}
		group by b.warehouse"""
	)
	by_category = defaultdict(float)
	for r in in_stock:
		by_category[r.item_group] += r.value

	ages = [0.0, 0.0, 0.0, 0.0]
	for r in in_stock:
		age = date_diff(ctx.today, r.last_in) if r.last_in else 999
		ages[0 if age <= 30 else 1 if age <= 45 else 2 if age <= 90 else 3] += r.value

	movers = {"fast": 0, "normal": 0, "slow": 0, "dead": 0}
	for r in in_stock:
		d = r.days_unsold if r.days_unsold is not None else 999
		key = "fast" if d <= 15 else "normal" if d < ctx.slow_days else "slow" if d < ctx.dead_days else "dead"
		movers[key] += 1

	# ABC classes by revenue in the period (A = first 80%, B = next 15%, C = rest).
	items = item_lines(ctx, "sii.item_code", extra_select=", max(sii.item_name) item_name")
	total = sum(flt(r.revenue) for r in items) or 1
	abc = {"A": [0, 0.0], "B": [0, 0.0], "C": [0, 0.0]}
	cum = 0.0
	for r in items:
		cls = "A" if cum / total < 0.8 else "B" if cum / total < 0.95 else "C"
		cum += flt(r.revenue)
		abc[cls][0] += 1
		abc[cls][1] += flt(r.revenue)
		r.abc = cls

	by_code = {r.item_code: r for r in stock}
	perf = []
	for r in items[:25]:
		s = by_code.get(r.label)
		perf.append(
			{
				"label": r.item_name,
				"abc": r.abc,
				"qty": flt(r.qty),
				"revenue": flt(r.revenue),
				"profit": flt(r.revenue) - flt(r.cost),
				"margin": margin(flt(r.revenue), flt(r.cost)),
				"stock": s.qty if s else None,
				"cover": round(s.days_cover, 1) if s and s.days_cover is not None else None,
			}
		)

	scatter = [
		{
			"label": r.item_name,
			"x": flt(r.qty),
			"y": margin(flt(r.revenue), flt(r.cost)) or 0,
			"r": flt(r.revenue),
			"group": r.abc,
		}
		for r in items[:60]
	]

	low_rows = [
		{
			"label": r.item_name,
			"qty": r.qty,
			"daily": round(r.daily, 1),
			"cover": round(r.days_cover, 1) if r.days_cover is not None else None,
			"reorder": r.reorder_level or None,
		}
		for r in low[:12]
	]

	return {
		"kpis": [
			kpi(_("Stock Value"), stock_value, sub=_("at cost, as of today")),
			kpi(_("Retail Value"), retail_value, sub=_("at selling price")),
			kpi(_("Items In Stock"), len(in_stock), fmt="num", sub=_("{0} units").format(f"{sum(r.qty for r in in_stock):,.0f}")),
			kpi(_("Out Of Stock"), len(oos), fmt="num", good="down"),
			kpi(_("Low Stock"), len(low), fmt="num", good="down", sub=_("under {0} days of cover").format(ctx.reorder_days)),
			kpi(_("Dead Stock"), sum(r.value for r in dead), good="down", sub=_("{0} items, {1}+ days").format(len(dead), ctx.dead_days)),
		],
		"visuals": [
			visual("bar", _("Stock value by warehouse"), top_n_with_other(by_warehouse, 8), span=4, period=False),
			visual(
				"treemap",
				_("Stock value by category"),
				top_n_with_other([{"label": k, "value": v} for k, v in by_category.items()], 14),
				span=8,
				period=False,
			),
			visual(
				"column",
				_("Stock age · days since received"),
				{"labels": ["0–30", "31–45", "46–90", "90+"], "series": [{"name": _("Stock value"), "values": ages}]},
				span=4,
				period=False,
			),
			visual(
				"donut",
				_("ABC analysis · revenue share"),
				[
					{"label": _("A · {0} items").format(abc["A"][0]), "value": abc["A"][1]},
					{"label": _("B · {0} items").format(abc["B"][0]), "value": abc["B"][1]},
					{"label": _("C · {0} items").format(abc["C"][0]), "value": abc["C"][1]},
				],
				span=4,
			),
			visual(
				"funnel",
				_("Stock movement · items"),
				[
					{"label": _("Fast (≤15 days)"), "value": movers["fast"]},
					{"label": _("Normal"), "value": movers["normal"]},
					{"label": _("Slow ({0}+ days)").format(ctx.slow_days), "value": movers["slow"]},
					{"label": _("Dead ({0}+ days)").format(ctx.dead_days), "value": movers["dead"]},
				],
				span=4,
				fmt="num",
				period=False,
			),
			visual(
				"scatter",
				_("Items · units sold vs margin % (size = revenue)"),
				{"points": scatter, "x_label": _("Units sold"), "y_label": _("Margin %")},
				span=7,
				height=360,
			),
			visual(
				"table",
				_("Low stock · reorder soon"),
				{
					"columns": [
						{"key": "label", "label": _("Item")},
						{"key": "qty", "label": _("In stock"), "fmt": "num"},
						{"key": "daily", "label": _("Sells/day"), "fmt": "num1"},
						{"key": "cover", "label": _("Days left"), "fmt": "num1", "style": "alert"},
					],
					"rows": low_rows,
				},
				span=5,
				height=360,
				period=False,
			),
			visual(
				"matrix",
				_("Item performance · top 25"),
				{
					"columns": [
						{"key": "label", "label": _("Item")},
						{"key": "abc", "label": _("Class"), "style": "tag"},
						{"key": "qty", "label": _("Units sold"), "fmt": "num"},
						{"key": "revenue", "label": _("Revenue"), "fmt": "money", "style": "bar"},
						{"key": "profit", "label": _("Gross profit"), "fmt": "money", "style": "bar"},
						{"key": "margin", "label": _("Margin %"), "fmt": "pct", "style": "scale"},
						{"key": "stock", "label": _("In stock"), "fmt": "num"},
						{"key": "cover", "label": _("Days cover"), "fmt": "num1", "style": "alert"},
					],
					"rows": perf,
					"total": True,
				},
				span=12,
				height=None,
			),
		],
	}


def _finance(ctx):
	profit_daily = daily_profit(ctx, ctx.from_date, ctx.to_date)
	prev_profit = daily_profit(ctx, ctx.prev_from, ctx.prev_to)
	sales = sum(v[0] for v in profit_daily.values())
	cogs = sum(v[1] for v in profit_daily.values())
	p_sales = sum(v[0] for v in prev_profit.values())
	p_cogs = sum(v[1] for v in prev_profit.values())
	exp_daily = daily_expenses(ctx, ctx.from_date, ctx.to_date)
	expenses = sum(exp_daily.values())
	p_expenses = expenses_total(ctx, ctx.prev_from, ctx.prev_to)

	sales_daily = daily_totals(ctx, "Sales Invoice")
	purchase_daily = daily_totals(ctx, "Purchase Invoice")

	sales_b = series(ctx, {d: v[0] for d, v in profit_daily.items()})
	cost_b = series(ctx, {d: v[1] for d, v in profit_daily.items()})

	cash_acc = "acc.account_type in ('Cash', 'Bank')"
	opening = ctx.scalar(
		f"""select sum(gle.debit - gle.credit) from `tabGL Entry` gle
		join `tabAccount` acc on acc.name = gle.account
		where {gl_cond(ctx)} and {cash_acc} and gle.posting_date < %(from_date)s"""
	)
	flow = ctx.sql(
		f"""select coalesce(sum(gle.debit), 0) money_in, coalesce(sum(gle.credit), 0) money_out
		from `tabGL Entry` gle join `tabAccount` acc on acc.name = gle.account
		where {gl_cond(ctx)} and {cash_acc} and gle.posting_date between %(from_date)s and %(to_date)s"""
	)[0]
	money_in, money_out = flt(flow.money_in), flt(flow.money_out)

	expense_heads = ctx.sql(
		f"""select acc.account_name label, sum(gle.debit - gle.credit) value
		from `tabGL Entry` gle join `tabAccount` acc on acc.name = gle.account
		where {gl_cond(ctx)} and acc.root_type = 'Expense'
			and coalesce(acc.account_type, '') not in %(skip)s
			and gle.posting_date between %(from_date)s and %(to_date)s
		group by acc.name, acc.account_name""",
		{"skip": NON_OPERATING_EXPENSE_TYPES},
	)

	def tax(doctype, f, t):
		return ctx.scalar(
			f"""select sum(d.base_total_taxes_and_charges) from `tab{doctype}` d
			where {ctx.doc_cond('d')} and d.posting_date between %(f)s and %(t)s""",
			{"f": f, "t": t},
		)

	gst_out = tax("Sales Invoice", ctx.from_date, ctx.to_date)
	gst_in = tax("Purchase Invoice", ctx.from_date, ctx.to_date)

	receivable = outstanding_total(ctx, "Sales Invoice")
	payable = outstanding_total(ctx, "Purchase Invoice")

	def pl_row(label, cur, prev, bold=False, good="up"):
		return {"label": label, "current": cur, "previous": prev, "change": pct_change(cur, prev), "bold": bold, "good": good}

	gp, p_gp = sales - cogs, p_sales - p_cogs
	statement = [
		pl_row(_("Revenue"), sales, p_sales, bold=True),
		pl_row(_("Cost of goods sold"), cogs, p_cogs, good="down"),
		pl_row(_("Gross profit"), gp, p_gp, bold=True),
		pl_row(_("Operating expenses"), expenses, p_expenses, good="down"),
		pl_row(_("Net profit"), gp - expenses, p_gp - p_expenses, bold=True),
		pl_row(_("Tax collected on sales"), gst_out, tax("Sales Invoice", ctx.prev_from, ctx.prev_to)),
		pl_row(_("Tax paid on purchases"), gst_in, tax("Purchase Invoice", ctx.prev_from, ctx.prev_to), good="down"),
	]

	to_chase = ctx.sql(
		f"""select si.customer_name label, sum({outstanding('si')}) amount,
			max(datediff(%(today)s, si.due_date)) days
		from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.outstanding_amount > 0 and si.due_date < %(today)s
		group by si.customer, si.customer_name
		order by amount desc limit 10"""
	)

	return {
		"kpis": [
			kpi(_("Gross Profit"), gp, p_gp, spark=[s - c for s, c in zip(sales_b, cost_b)]),
			kpi(_("Expenses"), expenses, p_expenses, good="down", spark=series(ctx, exp_daily)),
			kpi(_("Net Profit"), gp - expenses, p_gp - p_expenses),
			kpi(_("Receivable"), receivable, good="down", sub=_("customers owe, as of today")),
			kpi(_("Payable"), payable, good=None, sub=_("you owe suppliers, as of today")),
			kpi(_("Cash & Bank"), cash_bank_balance(ctx), sub=_("balance as of today")),
		],
		"visuals": [
			visual(
				"line",
				_("Sales, purchases and expenses"),
				{
					"labels": labels(ctx),
					"series": [
						{"name": _("Sales"), "values": series(ctx, sales_daily), "area": True},
						{"name": _("Purchases"), "values": series(ctx, purchase_daily), "area": True},
						{"name": _("Expenses"), "values": series(ctx, exp_daily)},
					],
				},
				span=8,
			),
			visual(
				"waterfall",
				_("Cash movement"),
				[
					{"label": _("Opening"), "value": opening, "kind": "total"},
					{"label": _("Money in"), "value": money_in},
					{"label": _("Money out"), "value": -money_out},
					{"label": _("Closing"), "value": opening + money_in - money_out, "kind": "total"},
				],
				span=4,
			),
			visual(
				"line",
				_("Gross margin % trend"),
				{
					"labels": labels(ctx),
					"series": [{"name": _("Margin %"), "values": [margin(s, c) or 0 for s, c in zip(sales_b, cost_b)], "area": True}],
				},
				span=4,
				fmt="pct",
			),
			visual(
				"column",
				_("Receivable vs payable · age in days"),
				{
					"labels": ["0–30", "31–60", "61–90", "90+"],
					"series": [
						{"name": _("Receivable"), "values": ageing(ctx, "Sales Invoice")},
						{"name": _("Payable"), "values": ageing(ctx, "Purchase Invoice")},
					],
				},
				span=4,
				period=False,
			),
			visual("donut", _("Expense breakdown"), top_n_with_other(expense_heads, 5), span=4),
			visual("statement", _("Profit & loss statement"), {"rows": statement}, span=7, height=None),
			visual(
				"table",
				_("Overdue customers to chase"),
				{
					"columns": [
						{"key": "label", "label": _("Customer")},
						{"key": "amount", "label": _("Overdue"), "fmt": "money", "style": "bar"},
						{"key": "days", "label": _("Days late"), "fmt": "num", "style": "late"},
					],
					"rows": [{"label": r.label, "amount": flt(r.amount), "days": cint(r.days)} for r in to_chase],
				},
				span=5,
				height=None,
				period=False,
			),
		],
	}


def _customers(ctx):
	revenue, _inv = sales_total(ctx, ctx.from_date, ctx.to_date)
	total_customers = frappe.db.count("Customer", {"disabled": 0})

	def buyer_counts(f, t):
		row = ctx.sql(
			f"""select count(*) active,
				sum(case when b.bills >= 2 then 1 else 0 end) repeat_buyers,
				sum(case when b.bills >= 5 then 1 else 0 end) loyal
			from (
				select si.customer, count(*) bills from `tabSales Invoice` si
				where {ctx.doc_cond('si')} and si.is_return = 0 and si.posting_date between %(f)s and %(t)s
				group by si.customer
			) b""",
			{"f": f, "t": t},
		)[0]
		return cint(row.active), cint(row.repeat_buyers), cint(row.loyal)

	active, repeat_buyers, loyal = buyer_counts(ctx.from_date, ctx.to_date)
	p_active, p_repeat, _l = buyer_counts(ctx.prev_from, ctx.prev_to)

	# Revenue from customers whose first-ever bill falls in the period vs returning ones.
	new_daily, ret_daily = defaultdict(float), defaultdict(float)
	new_customers = set()
	for r in ctx.sql(
		f"""select si.posting_date day, si.customer, fc.first_date, sum(si.base_net_total) value
		from `tabSales Invoice` si
		join (
			select s0.customer, min(s0.posting_date) first_date from `tabSales Invoice` s0
			where {ctx.doc_cond('s0')} and s0.is_return = 0 group by s0.customer
		) fc on fc.customer = si.customer
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s
		group by si.posting_date, si.customer, fc.first_date"""
	):
		if getdate(r.first_date) >= getdate(ctx.from_date):
			new_daily[r.day] += flt(r.value)
			new_customers.add(r.customer)
		else:
			ret_daily[r.day] += flt(r.value)

	p_new = cint(
		ctx.scalar(
			f"""select count(*) from (
				select s0.customer, min(s0.posting_date) first_date from `tabSales Invoice` s0
				where {ctx.doc_cond('s0')} and s0.is_return = 0 group by s0.customer
			) fc where fc.first_date between %(f)s and %(t)s""",
			{"f": ctx.prev_from, "t": ctx.prev_to},
		)
	)

	top_customers = ctx.sql(
		f"""select si.customer, si.customer_name label, sum(si.base_net_total) revenue,
			sum(case when si.is_return = 0 then 1 else 0 end) bills, max(si.posting_date) last_bill
		from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s
		group by si.customer, si.customer_name having revenue > 0
		order by revenue desc limit 12"""
	)
	dues = {}
	if top_customers:
		dues = dict(
			ctx.sql(
				f"""select si.customer, sum({outstanding('si')}) from `tabSales Invoice` si
				where {ctx.doc_cond('si')} and si.outstanding_amount > 0 and si.customer in %(customers)s
				group by si.customer""",
				{"customers": tuple(r.customer for r in top_customers)},
				as_dict=False,
			)
		)

	suppliers = ctx.sql(
		f"""select pi.supplier_name label, sum(pi.base_net_total) value
		from `tabPurchase Invoice` pi
		where {ctx.doc_cond('pi')} and pi.posting_date between %(from_date)s and %(to_date)s
		group by pi.supplier, pi.supplier_name"""
	)
	active_suppliers = len([r for r in suppliers if flt(r.value) > 0])
	purchase_groups = ctx.sql(
		f"""select pii.item_group label, sum(pii.base_net_amount) value
		from `tabPurchase Invoice Item` pii
		join `tabPurchase Invoice` pi on pi.name = pii.parent
		where {ctx.doc_cond('pi')} and pi.posting_date between %(from_date)s and %(to_date)s
		group by pii.item_group"""
	)

	return {
		"kpis": [
			kpi(_("Customers"), total_customers, fmt="num", sub=_("active records")),
			kpi(_("Buying Customers"), active, p_active, fmt="num"),
			kpi(_("New Customers"), len(new_customers), p_new, fmt="num", sub=_("first bill in this period")),
			kpi(
				_("Repeat Rate"),
				round(repeat_buyers / active * 100, 1) if active else None,
				round(p_repeat / p_active * 100, 1) if p_active else None,
				fmt="pct",
				sub=_("bought 2+ times"),
			),
			kpi(_("Revenue / Customer"), revenue / active if active else 0),
			kpi(_("Active Suppliers"), active_suppliers, fmt="num", good=None),
		],
		"visuals": [
			visual(
				"funnel",
				_("Customer funnel"),
				[
					{"label": _("All customers"), "value": total_customers},
					{"label": _("Bought this period"), "value": active},
					{"label": _("Bought 2+ times"), "value": repeat_buyers},
					{"label": _("Bought 5+ times"), "value": loyal},
				],
				span=4,
				fmt="num",
			),
			visual(
				"column",
				_("Revenue · new vs returning customers"),
				{
					"labels": labels(ctx),
					"stacked": True,
					"series": [
						{"name": _("Returning"), "values": series(ctx, ret_daily)},
						{"name": _("New"), "values": series(ctx, new_daily)},
					],
				},
				span=8,
			),
			visual("donut", _("Revenue by customer group"), group_totals(ctx, "customer_group", 5), span=4),
			visual("bar", _("Revenue by territory"), group_totals(ctx, "territory", 8), span=4),
			visual("bar", _("Top suppliers by purchases"), top_n_with_other(suppliers, 8), span=4),
			visual(
				"matrix",
				_("Top customers"),
				{
					"columns": [
						{"key": "label", "label": _("Customer")},
						{"key": "revenue", "label": _("Revenue"), "fmt": "money", "style": "bar"},
						{"key": "bills", "label": _("Bills"), "fmt": "num"},
						{"key": "avg", "label": _("Avg bill"), "fmt": "money"},
						{"key": "due", "label": _("Outstanding"), "fmt": "money", "style": "alert_money"},
						{"key": "last_bill", "label": _("Last bill"), "fmt": "date"},
					],
					"rows": [
						{
							"label": r.label,
							"revenue": flt(r.revenue),
							"bills": cint(r.bills),
							"avg": flt(r.revenue) / cint(r.bills) if cint(r.bills) else None,
							"due": flt(dues.get(r.customer)),
							"last_bill": str(r.last_bill),
						}
						for r in top_customers
					],
				},
				span=7,
				height=None,
			),
			visual("donut", _("Purchases by category"), top_n_with_other(purchase_groups, 5), span=5),
		],
	}
