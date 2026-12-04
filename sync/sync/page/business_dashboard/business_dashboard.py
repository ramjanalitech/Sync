# Copyright (c) 2026, RamjanAli Lal and contributors
# For license information, please see license.txt

"""Data for the Business Dashboard page (/app/business-dashboard).

Each tab of the page calls `get_dashboard_data` once with its view name.
"Shop" is the Branch accounting dimension: sales, purchases, orders and GL
entries are filtered by their `branch`; stock is filtered by the warehouses
mapped to that branch in Business Dashboard Setting.
All sales amounts are net of tax (base_net_total), in company currency.
"""

import math
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import (
	add_days,
	add_months,
	cint,
	date_diff,
	flt,
	get_first_day,
	get_last_day,
	get_quarter_start,
	getdate,
	nowdate,
)

ROLES = ("System Manager", "Accounts Manager", "Sales Manager", "Stock Manager")
VIEWS = ("overview", "sales", "stock", "profit", "parties")
PERIODS = (
	"today",
	"yesterday",
	"last_7_days",
	"last_30_days",
	"this_month",
	"last_month",
	"this_quarter",
	"this_fiscal_year",
	"custom",
)
# Expense accounts that are not operating expenses (cost of goods, stock moves, rounding).
NON_OPERATING_EXPENSE_TYPES = (
	"Cost of Goods Sold",
	"Stock Adjustment",
	"Round Off",
	"Expenses Included In Valuation",
	"Expenses Included In Asset Valuation",
	"Stock Received But Not Billed",
	"Depreciation",
)


@frappe.whitelist()
def get_filters():
	frappe.only_for(ROLES)
	ctx = Context(None)
	return {
		"company": ctx.company,
		"currency": frappe.get_cached_value("Company", ctx.company, "default_currency"),
		"shops": frappe.get_all("Branch", pluck="name", order_by="name"),
	}


@frappe.whitelist()
def get_dashboard_data(view="overview", shop=None, period="this_month", from_date=None, to_date=None):
	frappe.only_for(ROLES)
	if view not in VIEWS:
		frappe.throw(_("Unknown dashboard view: {0}").format(view))
	if shop and not frappe.db.exists("Branch", shop):
		frappe.throw(_("Shop {0} does not exist").format(shop))

	ctx = Context(shop or None, period, from_date, to_date)
	data = globals()[f"_{view}"](ctx)
	data["meta"] = {
		"company": ctx.company,
		"as_of": str(ctx.today),
		"period": ctx.period,
		"from_date": str(ctx.from_date),
		"to_date": str(ctx.to_date),
		"prev_from": str(ctx.prev_from),
		"prev_to": str(ctx.prev_to),
		"stock_note": ctx.stock_note,
	}
	return data


class Context:
	def __init__(self, shop, period="this_month", from_date=None, to_date=None):
		settings = frappe.get_cached_doc("Business Dashboard Setting")
		self.settings = settings
		self.company = settings.company or frappe.defaults.get_user_default("Company")
		if not self.company:
			self.company = frappe.db.get_single_value("Global Defaults", "default_company")
		if not self.company:
			frappe.throw(_("Set a Company in Business Dashboard Setting"))

		self.shop = shop
		self.today = getdate(nowdate())
		self.month_start = get_first_day(self.today)
		self.month_end = get_last_day(self.today)
		self.period = period if period in PERIODS else "this_month"
		self.from_date, self.to_date, self.prev_from, self.prev_to = resolve_period(
			self, self.period, from_date, to_date
		)
		self.reorder_days = cint(settings.reorder_days) or 15
		self.slow_days = cint(settings.slow_moving_days) or 30
		self.dead_days = cint(settings.dead_stock_days) or 90

		self.warehouses = None
		self.stock_note = None
		if shop:
			mapped = [r.warehouse for r in settings.shops if r.branch == shop and r.warehouse]
			if mapped:
				whs = set()
				for wh in mapped:
					whs.add(wh)
					whs.update(frappe.db.get_descendants("Warehouse", wh) or [])
				self.warehouses = tuple(whs)
			else:
				self.stock_note = _(
					"No warehouse is mapped to {0} in Business Dashboard Setting, so stock shows all shops."
				).format(shop)

		self.params = {
			"company": self.company,
			"shop": shop,
			"warehouses": self.warehouses,
			"today": self.today,
			"month_start": self.month_start,
			"from_date": self.from_date,
			"to_date": self.to_date,
			"company_currency": frappe.get_cached_value("Company", self.company, "default_currency"),
		}
		self._stock = None

	# --- SQL condition helpers -------------------------------------------------
	def doc_cond(self, alias):
		"""Submitted documents of this company (and shop)."""
		cond = f"{alias}.docstatus = 1 and {alias}.company = %(company)s"
		if self.shop:
			cond += f" and {alias}.branch = %(shop)s"
		return cond

	def wh_cond(self, wh_field):
		if self.warehouses:
			return f" and {wh_field} in %(warehouses)s"
		return ""

	def sql(self, query, extra=None, as_dict=True):
		params = dict(self.params)
		if extra:
			params.update(extra)
		return frappe.db.sql(query, params, as_dict=as_dict)

	def scalar(self, query, extra=None):
		rows = self.sql(query, extra, as_dict=False)
		return flt(rows[0][0]) if rows and rows[0][0] is not None else 0.0


# ---------------------------------------------------------------------------
# Shared building blocks
# ---------------------------------------------------------------------------


def sales_total(ctx, from_date, to_date):
	"""Net sales (returns subtracted) and number of (non-return) invoices."""
	row = ctx.sql(
		f"""select coalesce(sum(si.base_net_total), 0) amount,
			coalesce(sum(case when si.is_return = 0 then 1 else 0 end), 0) invoices
		from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.posting_date between %(f)s and %(t)s""",
		{"f": from_date, "t": to_date},
	)[0]
	return flt(row.amount), cint(row.invoices)


def gross_profit(ctx, from_date, to_date):
	"""(net sales, cost of goods sold) from invoice lines' valuation rate."""
	row = ctx.sql(
		f"""select coalesce(sum(sii.base_net_amount), 0) sales,
			coalesce(sum(sii.incoming_rate * sii.stock_qty), 0) cost
		from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where {ctx.doc_cond('si')} and si.posting_date between %(f)s and %(t)s""",
		{"f": from_date, "t": to_date},
	)[0]
	return flt(row.sales), flt(row.cost)


def pct_change(current, previous):
	if not previous:
		return None
	return round((current - previous) / abs(previous) * 100, 1)


def resolve_period(ctx, period, from_date, to_date):
	"""(from, to, previous_from, previous_to) for a preset or custom range.

	Calendar presets compare with the same stretch of the previous month /
	quarter / year; other ranges compare with the same number of days just before.
	"""
	today = ctx.today
	prev = None
	if period == "today":
		f = t = today
	elif period == "yesterday":
		f = t = getdate(add_days(today, -1))
	elif period == "last_7_days":
		f, t = getdate(add_days(today, -6)), today
	elif period == "last_30_days":
		f, t = getdate(add_days(today, -29)), today
	elif period == "this_month":
		f, t = ctx.month_start, today
		pf = getdate(add_months(f, -1))
		prev = (pf, min(getdate(add_months(t, -1)), getdate(get_last_day(pf))))
	elif period == "last_month":
		f = getdate(add_months(ctx.month_start, -1))
		t = getdate(get_last_day(f))
		pf = getdate(add_months(f, -1))
		prev = (pf, getdate(get_last_day(pf)))
	elif period == "this_quarter":
		f, t = getdate(get_quarter_start(today)), today
		pf = getdate(add_months(f, -3))
		prev = (pf, min(getdate(add_months(t, -3)), getdate(add_days(f, -1))))
	elif period == "this_fiscal_year":
		from erpnext.accounts.utils import get_fiscal_year

		f = getdate(get_fiscal_year(today, company=ctx.company)[1])
		t = today
		pf = getdate(add_months(f, -12))
		prev = (pf, min(getdate(add_months(t, -12)), getdate(add_days(f, -1))))
	else:  # custom
		if not from_date or not to_date:
			frappe.throw(_("Select both From Date and To Date"))
		f, t = getdate(from_date), getdate(to_date)
		if f > t:
			frappe.throw(_("From Date cannot be after To Date"))
		if date_diff(t, f) > 366 * 5:
			frappe.throw(_("Please select a range of 5 years or less"))

	if not prev:
		days = date_diff(t, f) + 1
		pt = getdate(add_days(f, -1))
		prev = (getdate(add_days(pt, -(days - 1))), pt)
	return f, t, prev[0], prev[1]


def trend_buckets(from_date, to_date):
	"""Bucket start dates and labels: daily up to 31 days, weekly up to ~4 months, else monthly."""
	days = date_diff(to_date, from_date) + 1
	if days <= 31:
		starts = [getdate(add_days(from_date, i)) for i in range(days)]
		return "day", starts, [d.strftime("%d %b") if days > 14 else d.strftime("%d") for d in starts]
	if days <= 120:
		first = getdate(add_days(from_date, -getdate(from_date).weekday()))
		starts = []
		d = first
		while d <= getdate(to_date):
			starts.append(d)
			d = getdate(add_days(d, 7))
		return "week", starts, [d.strftime("%d %b") for d in starts]
	starts = []
	d = getdate(get_first_day(from_date))
	while d <= getdate(to_date):
		starts.append(d)
		d = getdate(add_months(d, 1))
	return "month", starts, [d.strftime("%b %y") if len(starts) > 12 else d.strftime("%b") for d in starts]


def bucket_values(from_date, to_date, daily):
	"""Sum a {date: value} dict into the trend buckets for the range."""
	unit, starts, labels = trend_buckets(from_date, to_date)
	values = [0.0] * len(starts)
	for day, value in daily.items():
		day = getdate(day)
		if unit == "day":
			key = day
		elif unit == "week":
			key = getdate(add_days(day, -day.weekday()))
		else:
			key = getdate(get_first_day(day))
		try:
			values[starts.index(key)] += flt(value)
		except ValueError:
			pass
	return {"labels": labels, "values": values, "unit": unit}


def daily_totals(ctx, doctype, from_date=None, to_date=None):
	rows = ctx.sql(
		f"""select d.posting_date day, sum(d.base_net_total) amount
		from `tab{doctype}` d
		where {ctx.doc_cond('d')} and d.posting_date between %(f)s and %(t)s
		group by d.posting_date""",
		{"f": from_date or ctx.from_date, "t": to_date or ctx.to_date},
	)
	return {r.day: flt(r.amount) for r in rows}


def period_trend(ctx, doctype):
	return bucket_values(ctx.from_date, ctx.to_date, daily_totals(ctx, doctype))


def month_list(ctx, count):
	return [getdate(add_months(ctx.month_start, -i)) for i in range(count - 1, -1, -1)]


def monthly_totals(ctx, doctype, count):
	"""Net total per month for Sales Invoice / Purchase Invoice."""
	months = month_list(ctx, count)
	rows = ctx.sql(
		f"""select year(d.posting_date) y, month(d.posting_date) m, sum(d.base_net_total) amount
		from `tab{doctype}` d
		where {ctx.doc_cond('d')} and d.posting_date between %(f)s and %(t)s
		group by y, m""",
		{"f": months[0], "t": ctx.month_end},
	)
	by_month = {(r.y, r.m): flt(r.amount) for r in rows}
	return [by_month.get((m.year, m.month), 0.0) for m in months], [m.strftime("%b") for m in months]


def top_n_with_other(rows, n, label_key="label", value_key="value"):
	rows = [r for r in rows if flt(r[value_key]) > 0]
	rows.sort(key=lambda r: r[value_key], reverse=True)
	head = [{"label": r[label_key] or _("Not set"), "value": flt(r[value_key])} for r in rows[:n]]
	other = sum(flt(r[value_key]) for r in rows[n:])
	if other:
		head.append({"label": _("Other"), "value": other})
	return head


def outstanding(alias):
	"""SQL for an invoice's outstanding amount in company currency.

	outstanding_amount is kept in the party account currency, which is the
	company currency unless the party uses a foreign-currency account.
	"""
	return (
		f"({alias}.outstanding_amount * case when {alias}.party_account_currency = %(company_currency)s"
		f" then 1 else {alias}.conversion_rate end)"
	)


def outstanding_total(ctx, doctype):
	return ctx.scalar(
		f"""select sum({outstanding('d')})
		from `tab{doctype}` d
		where {ctx.doc_cond('d')} and d.outstanding_amount > 0"""
	)


def cash_bank_balance(ctx):
	cond = "gle.company = %(company)s and gle.is_cancelled = 0 and gle.posting_date <= %(today)s"
	if ctx.shop:
		cond += " and gle.branch = %(shop)s"
	return ctx.scalar(
		f"""select sum(gle.debit - gle.credit)
		from `tabGL Entry` gle
		join `tabAccount` acc on acc.name = gle.account
		where {cond} and acc.account_type in ('Cash', 'Bank')"""
	)


def stock_items(ctx):
	"""One row per stock item in scope with quantity, value and movement dates."""
	if ctx._stock is not None:
		return ctx._stock

	rows = ctx.sql(
		f"""select b.item_code, i.item_name, i.item_group, i.stock_uom,
			sum(b.actual_qty) qty, sum(b.stock_value) value
		from `tabBin` b
		join `tabItem` i on i.name = b.item_code
		join `tabWarehouse` w on w.name = b.warehouse
		where w.company = %(company)s and i.disabled = 0 and i.is_stock_item = 1
			{ctx.wh_cond('b.warehouse')}
		group by b.item_code, i.item_name, i.item_group, i.stock_uom"""
	)
	items = {r.item_code: r for r in rows}
	for r in rows:
		r.qty = flt(r.qty)
		r.value = flt(r.value)
		r.last_sold = r.first_in = r.last_in = None
		r.sold_30 = r.sold_90 = r.sold_90_value = 0.0
		r.reorder_level = 0.0

	if not items:
		ctx._stock = []
		return ctx._stock

	since_90 = add_days(ctx.today, -89)
	since_30 = add_days(ctx.today, -29)
	for s in ctx.sql(
		f"""select sii.item_code, max(si.posting_date) last_sold,
			sum(case when si.posting_date >= %(s90)s then sii.stock_qty else 0 end) q90,
			sum(case when si.posting_date >= %(s30)s then sii.stock_qty else 0 end) q30,
			sum(case when si.posting_date >= %(s90)s then sii.base_net_amount else 0 end) v90
		from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where {ctx.doc_cond('si')} and si.is_return = 0 {ctx.wh_cond('sii.warehouse')}
		group by sii.item_code""",
		{"s90": since_90, "s30": since_30},
	):
		if r := items.get(s.item_code):
			r.last_sold = s.last_sold
			r.sold_90, r.sold_30, r.sold_90_value = flt(s.q90), flt(s.q30), flt(s.v90)

	for s in ctx.sql(
		f"""select sle.item_code, min(sle.posting_date) first_in, max(sle.posting_date) last_in
		from `tabStock Ledger Entry` sle
		where sle.company = %(company)s and sle.is_cancelled = 0 and sle.actual_qty > 0
			{ctx.wh_cond('sle.warehouse')}
		group by sle.item_code"""
	):
		if r := items.get(s.item_code):
			r.first_in, r.last_in = s.first_in, s.last_in

	for s in ctx.sql(
		f"""select ir.parent item_code, sum(ir.warehouse_reorder_level) level
		from `tabItem Reorder` ir
		join `tabWarehouse` w on w.name = ir.warehouse
		where ir.parenttype = 'Item' and w.company = %(company)s {ctx.wh_cond('ir.warehouse')}
		group by ir.parent"""
	):
		if r := items.get(s.item_code):
			r.reorder_level = flt(s.level)

	for r in rows:
		r.daily = r.sold_30 / 30.0
		ref = r.last_sold or r.first_in
		r.days_unsold = date_diff(ctx.today, ref) if ref else None
		r.days_cover = (r.qty / r.daily) if r.daily else None

	ctx._stock = rows
	return rows


def low_stock_items(ctx):
	"""In-stock items below reorder level or with less than `reorder_days` of cover."""
	low = []
	for r in stock_items(ctx):
		if r.qty <= 0:
			continue
		below_level = r.reorder_level and r.qty <= r.reorder_level
		short_cover = r.days_cover is not None and r.days_cover < ctx.reorder_days
		if below_level or short_cover:
			low.append(r)
	low.sort(key=lambda r: (r.days_cover if r.days_cover is not None else 9999, r.qty))
	return low


def out_of_stock_items(ctx):
	return [r for r in stock_items(ctx) if r.qty <= 0]


def selling_price_list():
	return frappe.db.get_single_value("Selling Settings", "selling_price_list")


def pending_po_count(ctx):
	return cint(
		ctx.scalar(
			f"""select count(*) from `tabPurchase Order` po
			where {ctx.doc_cond('po')} and po.status in ('To Receive and Bill', 'To Receive')"""
		)
	)


def top_suppliers(ctx, limit):
	return ctx.sql(
		f"""select pi.supplier_name label, sum(pi.base_net_total) value
		from `tabPurchase Invoice` pi
		where {ctx.doc_cond('pi')} and pi.posting_date between %(from_date)s and %(to_date)s
		group by pi.supplier, pi.supplier_name
		having value > 0
		order by value desc limit {cint(limit)}"""
	)


def payment_mode_totals(ctx):
	"""Money received in the period by mode: POS payments + customer receipts,
	plus the unpaid balance of the period's bills as "Credit"."""
	modes = defaultdict(float)
	for r in ctx.sql(
		f"""select sip.mode_of_payment label, sum(sip.base_amount) value
		from `tabSales Invoice Payment` sip
		join `tabSales Invoice` si on si.name = sip.parent
		where {ctx.doc_cond('si')} and si.is_pos = 1
			and si.posting_date between %(from_date)s and %(to_date)s
		group by sip.mode_of_payment"""
	):
		modes[r.label] += flt(r.value)
	for r in ctx.sql(
		f"""select pe.mode_of_payment label, sum(pe.base_received_amount) value
		from `tabPayment Entry` pe
		where {ctx.doc_cond('pe')} and pe.payment_type = 'Receive' and pe.party_type = 'Customer'
			and pe.posting_date between %(from_date)s and %(to_date)s
		group by pe.mode_of_payment"""
	):
		modes[r.label] += flt(r.value)
	credit = ctx.scalar(
		f"""select sum({outstanding('si')}) from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.is_return = 0 and si.outstanding_amount > 0
			and si.posting_date between %(from_date)s and %(to_date)s"""
	)
	if credit:
		modes[_("Credit")] += credit
	return [{"label": k, "value": v} for k, v in modes.items()]


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


def _overview(ctx):
	today_sales, today_invoices = sales_total(ctx, ctx.today, ctx.today)
	yesterday = add_days(ctx.today, -1)
	yesterday_sales, _inv = sales_total(ctx, yesterday, yesterday)

	period_sales, period_invoices = sales_total(ctx, ctx.from_date, ctx.to_date)
	prev_sales, _inv = sales_total(ctx, ctx.prev_from, ctx.prev_to)
	# The monthly target always tracks the current calendar month.
	month_sales, _inv = sales_total(ctx, ctx.month_start, ctx.today)

	p_sales, p_cost = gross_profit(ctx, ctx.from_date, ctx.to_date)
	lp_sales, lp_cost = gross_profit(ctx, ctx.prev_from, ctx.prev_to)
	margin = round((p_sales - p_cost) / p_sales * 100, 1) if p_sales else None
	last_margin = round((lp_sales - lp_cost) / lp_sales * 100, 1) if lp_sales else None

	stock = stock_items(ctx)
	in_stock = [r for r in stock if r.qty > 0]
	stock_value = sum(r.value for r in in_stock)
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

	units_sold = ctx.scalar(
		f"""select sum(sii.stock_qty) from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s"""
	)

	target = flt(ctx.settings.monthly_sales_target)
	days_left = date_diff(ctx.month_end, ctx.today) + 1

	sales_12, labels_12 = monthly_totals(ctx, "Sales Invoice", 12)
	period_sales_trend = period_trend(ctx, "Sales Invoice")
	period_purchase_trend = period_trend(ctx, "Purchase Invoice")

	top_items = ctx.sql(
		f"""select sii.item_name label, sum(sii.stock_qty) value, max(sii.stock_uom) uom
		from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s
		group by sii.item_code, sii.item_name
		having value > 0
		order by value desc limit 6"""
	)

	slow = [
		{
			"item": r.item_name,
			"item_code": r.item_code,
			"category": r.item_group,
			"qty": r.qty,
			"uom": r.stock_uom,
			"days": r.days_unsold,
			"value": r.value,
			"never_sold": not r.last_sold,
		}
		for r in in_stock
		if r.days_unsold is not None and r.days_unsold >= ctx.slow_days
	]
	slow.sort(key=lambda r: r["value"], reverse=True)

	by_category = ctx.sql(
		f"""select sii.item_group label, sum(sii.base_net_amount) value
		from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s
		group by sii.item_group"""
	)

	best_supplier = top_suppliers(ctx, 1)
	overdue_invoices = cint(
		ctx.scalar(
			f"""select count(*) from `tabSales Invoice` si
			where {ctx.doc_cond('si')} and si.outstanding_amount > 0 and si.due_date < %(today)s"""
		)
	)
	draft_journals = frappe.db.count("Journal Entry", {"docstatus": 0, "company": ctx.company})

	customers = frappe.db.count("Customer", {"disabled": 0})
	new_customers = cint(
		frappe.db.sql(
			"""select count(*) from `tabCustomer`
			where disabled = 0 and date(creation) between %s and %s""",
			(ctx.from_date, ctx.to_date),
		)[0][0]
	)

	return {
		"target": {
			"target": target,
			"achieved": month_sales,
			"days_left": days_left,
			"need_per_day": max(target - month_sales, 0) / days_left if target else 0,
		},
		"kpis": {
			"today_sales": today_sales,
			"today_change": pct_change(today_sales, yesterday_sales),
			"today_invoices": today_invoices,
			"period_sales": period_sales,
			"period_change": pct_change(period_sales, prev_sales),
			"period_invoices": period_invoices,
			"profit": p_sales - p_cost,
			"margin": margin,
			"margin_change": round(margin - last_margin, 1) if margin is not None and last_margin is not None else None,
			"stock_value": stock_value,
			"retail_value": retail_value,
			"customers": customers,
			"new_customers": new_customers,
			"items_in_stock": len(in_stock),
			"units_on_hand": sum(r.qty for r in in_stock),
			"out_of_stock": len(out_of_stock_items(ctx)),
			"units_sold": units_sold,
			"avg_bill": period_sales / period_invoices if period_invoices else 0,
		},
		"sales_12m": {"labels": labels_12, "values": sales_12},
		"top_items": top_items,
		"slow_moving": slow[:200],
		"slow_days": ctx.slow_days,
		"money": {
			"receivable": outstanding_total(ctx, "Sales Invoice"),
			"payable": outstanding_total(ctx, "Purchase Invoice"),
			"cash_bank": cash_bank_balance(ctx),
			"overdue_invoices": overdue_invoices,
		},
		"actions": {
			"low_stock": len(low_stock_items(ctx)),
			"pending_pos": pending_po_count(ctx),
			"draft_journals": draft_journals,
			"best_supplier": best_supplier[0].label if best_supplier else None,
		},
		"sales_by_category": top_n_with_other(by_category, 4),
		"sales_vs_purchase": {
			"labels": period_sales_trend["labels"],
			"sales": period_sales_trend["values"],
			"purchase": period_purchase_trend["values"],
			"unit": period_sales_trend["unit"],
		},
	}


def _sales(ctx):
	trend = period_trend(ctx, "Sales Invoice")

	by_shop = ctx.sql(
		f"""select si.branch label, sum(si.base_net_total) value
		from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s
		group by si.branch"""
	)

	payment_modes = top_n_with_other(payment_mode_totals(ctx), 4)

	top_customers = ctx.sql(
		f"""select si.customer_name label, sum(si.base_net_total) value
		from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s
		group by si.customer, si.customer_name
		having value > 0
		order by value desc limit 5"""
	)

	# Average sales per weekday: over the selected range when it spans 4+ weeks,
	# otherwise over the 12 weeks ending on the range's last day.
	wk_to = ctx.to_date
	wk_from = ctx.from_date if date_diff(wk_to, ctx.from_date) >= 27 else getdate(add_days(wk_to, -83))
	per_day = daily_totals(ctx, "Sales Invoice", wk_from, wk_to)
	weekday_totals, weekday_counts = [0.0] * 7, [0] * 7
	for i in range(date_diff(wk_to, wk_from) + 1):
		d = getdate(add_days(wk_from, i))
		weekday_totals[d.weekday()] += per_day.get(d, 0.0)
		weekday_counts[d.weekday()] += 1
	weekday_avg = [round(t / c, 2) if c else 0 for t, c in zip(weekday_totals, weekday_counts)]

	def returns_and_discounts(f, t):
		row = ctx.sql(
			f"""select
				coalesce(sum(case when si.is_return = 0 then si.base_net_total else 0 end), 0) gross,
				coalesce(-sum(case when si.is_return = 1 then si.base_net_total else 0 end), 0) returns,
				coalesce(sum(case when si.is_return = 0 then si.base_discount_amount else 0 end), 0) bill_discount
			from `tabSales Invoice` si
			where {ctx.doc_cond('si')} and si.posting_date between %(f)s and %(t)s""",
			{"f": f, "t": t},
		)[0]
		line_discount = ctx.scalar(
			f"""select sum((sii.base_price_list_rate - sii.base_rate) * sii.qty)
			from `tabSales Invoice Item` sii
			join `tabSales Invoice` si on si.name = sii.parent
			where {ctx.doc_cond('si')} and si.is_return = 0
				and si.posting_date between %(f)s and %(t)s
				and sii.base_price_list_rate > sii.base_rate""",
			{"f": f, "t": t},
		)
		discount = flt(row.bill_discount) + line_discount
		gross = flt(row.gross)
		return {
			"returns": flt(row.returns),
			"returns_pct": round(flt(row.returns) / gross * 100, 1) if gross else None,
			"discounts": discount,
			"discounts_pct": round(discount / (gross + discount) * 100, 1) if gross + discount else None,
		}

	rd = returns_and_discounts(ctx.from_date, ctx.to_date)
	last_rd = returns_and_discounts(ctx.prev_from, ctx.prev_to)
	if rd["discounts_pct"] is not None and last_rd["discounts_pct"] is not None:
		rd["discount_trend"] = round(rd["discounts_pct"] - last_rd["discounts_pct"], 1)
	else:
		rd["discount_trend"] = None

	# Regular customers (3+ bills in the 6 months before their last bill) who stopped for 60+ days.
	stopped = ctx.sql(
		f"""select * from (
			select c.customer, c.customer_name, c.last_bought,
				(select sum(s2.base_net_total) from `tabSales Invoice` s2
				 where {ctx.doc_cond('s2')} and s2.customer = c.customer
					and s2.posting_date > date_sub(c.last_bought, interval 6 month)) / 6 usual,
				(select count(*) from `tabSales Invoice` s3
				 where {ctx.doc_cond('s3')} and s3.is_return = 0 and s3.customer = c.customer
					and s3.posting_date > date_sub(c.last_bought, interval 6 month)) bills
			from (
				select si.customer, max(si.customer_name) customer_name, max(si.posting_date) last_bought
				from `tabSales Invoice` si
				where {ctx.doc_cond('si')} and si.is_return = 0
				group by si.customer
				having last_bought <= %(cutoff)s
			) c
		) regular
		where regular.bills >= 3 and regular.usual > 0
		order by regular.usual desc limit 10""",
		{"cutoff": add_days(ctx.today, -60)},
	)
	for r in stopped:
		r.days = date_diff(ctx.today, r.last_bought)

	return {
		"trend": trend,
		"by_shop": top_n_with_other(by_shop, 4),
		"payment_modes": payment_modes,
		"top_customers": top_customers,
		"weekday_avg": {
			"labels": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
			"values": weekday_avg,
			"from_date": str(wk_from),
			"to_date": str(wk_to),
		},
		"returns_discounts": rd,
		"stopped_customers": stopped,
	}


def _stock(ctx):
	stock = stock_items(ctx)
	in_stock = [r for r in stock if r.qty > 0]

	by_category = defaultdict(float)
	for r in in_stock:
		by_category[r.item_group] += r.value

	ageing = [0.0, 0.0, 0.0, 0.0]  # by days since last receipt: 0-30, 31-45, 46-90, 90+
	for r in in_stock:
		age = date_diff(ctx.today, r.last_in) if r.last_in else 999
		ageing[0 if age <= 30 else 1 if age <= 45 else 2 if age <= 90 else 3] += r.value

	movers = {"fast": 0, "normal": 0, "slow": 0}
	for r in in_stock:
		d = r.days_unsold if r.days_unsold is not None else 999
		movers["fast" if d <= 15 else "normal" if d < ctx.slow_days else "slow"] += 1

	low = low_stock_items(ctx)
	low_list = [
		{
			"item": r.item_name,
			"qty": r.qty,
			"uom": r.stock_uom,
			"days_cover": round(r.days_cover, 1) if r.days_cover is not None else None,
			"reorder_level": r.reorder_level,
		}
		for r in low[:8]
	]
	reorder = [
		{
			"item": r.item_name,
			"qty": r.qty,
			"daily": round(r.daily, 1),
			"order": math.ceil(r.daily * ctx.reorder_days),
		}
		for r in low
		if r.daily
	][:10]

	oos = out_of_stock_items(ctx)
	lost_sales = sum(r.sold_90_value / 90.0 * 30 for r in oos)
	dead = [r for r in in_stock if r.days_unsold is not None and r.days_unsold >= ctx.dead_days]

	# Items whose latest purchase rate (last 30 days) is above the rate paid before that.
	since = add_days(ctx.today, -29)
	purchases = ctx.sql(
		f"""select pii.item_code, pi.posting_date, pii.base_net_rate / nullif(pii.conversion_factor, 0) rate
		from `tabPurchase Invoice Item` pii
		join `tabPurchase Invoice` pi on pi.name = pii.parent
		where {ctx.doc_cond('pi')} and pi.is_return = 0
			and pii.item_code in (
				select pii2.item_code from `tabPurchase Invoice Item` pii2
				join `tabPurchase Invoice` pi2 on pi2.name = pii2.parent
				where {ctx.doc_cond('pi2')} and pi2.posting_date >= %(since)s)
		order by pi.posting_date, pi.posting_time""",
		{"since": since},
	)
	last_before, last_recent = {}, {}
	for p in purchases:
		(last_recent if getdate(p.posting_date) >= getdate(since) else last_before)[p.item_code] = flt(p.rate)
	rate_rose = sum(
		1 for code, rate in last_recent.items() if code in last_before and rate > last_before[code] + 0.001
	)

	return {
		"value_by_category": top_n_with_other([{"label": k, "value": v} for k, v in by_category.items()], 4),
		"ageing": {"labels": ["0–30", "31–45", "46–90", "90+"], "values": ageing},
		"movers": [
			{"label": _("Fast (sold in 15 days)"), "value": movers["fast"]},
			{"label": _("Normal"), "value": movers["normal"]},
			{"label": _("Slow ({0}+ days)").format(ctx.slow_days), "value": movers["slow"]},
		],
		"low_stock": low_list,
		"reorder": reorder,
		"reorder_days": ctx.reorder_days,
		"problems": {
			"out_of_stock": len(oos),
			"lost_sales": lost_sales,
			"dead_items": len(dead),
			"dead_value": sum(r.value for r in dead),
			"dead_days": ctx.dead_days,
			"rate_rose": rate_rose,
		},
	}


def _profit(ctx):
	sales_trend = period_trend(ctx, "Sales Invoice")
	purchase_trend = period_trend(ctx, "Purchase Invoice")

	month_lines = f"""from `tabSales Invoice Item` sii
		join `tabSales Invoice` si on si.name = sii.parent
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s"""

	margin_by_category = [
		{"label": r.label, "value": round((flt(r.sales) - flt(r.cost)) / flt(r.sales) * 100, 1), "sales": flt(r.sales)}
		for r in ctx.sql(
			f"""select sii.item_group label, sum(sii.base_net_amount) sales,
				sum(sii.incoming_rate * sii.stock_qty) cost
			{month_lines}
			group by sii.item_group
			having sales > 0
			order by sales desc limit 6"""
		)
	]
	margin_by_category.sort(key=lambda r: r["value"], reverse=True)

	gl_cond = "gle.company = %(company)s and gle.is_cancelled = 0"
	if ctx.shop:
		gl_cond += " and gle.branch = %(shop)s"
	expenses = ctx.sql(
		f"""select acc.account_name label, sum(gle.debit - gle.credit) value
		from `tabGL Entry` gle
		join `tabAccount` acc on acc.name = gle.account
		where {gl_cond} and acc.root_type = 'Expense'
			and coalesce(acc.account_type, '') not in %(skip)s
			and gle.posting_date between %(from_date)s and %(to_date)s
		group by acc.name, acc.account_name""",
		{"skip": NON_OPERATING_EXPENSE_TYPES},
	)

	dues = [0.0, 0.0, 0.0, 0.0]
	for r in ctx.sql(
		f"""select si.posting_date, {outstanding('si')} amount
		from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.outstanding_amount > 0"""
	):
		age = date_diff(ctx.today, r.posting_date)
		dues[0 if age <= 30 else 1 if age <= 60 else 2 if age <= 90 else 3] += flt(r.amount)

	top_profit = ctx.sql(
		f"""select sii.item_name label, sum(sii.base_net_amount - sii.incoming_rate * sii.stock_qty) value
		{month_lines}
		group by sii.item_code, sii.item_name
		having value > 0
		order by value desc limit 5"""
	)

	below_cost = [
		{
			"item": r.item_name,
			"cost": flt(r.cost) / flt(r.qty),
			"sold_at": flt(r.sales) / flt(r.qty),
			"loss": (flt(r.sales) - flt(r.cost)) / flt(r.qty),
			"total_loss": flt(r.sales) - flt(r.cost),
		}
		for r in ctx.sql(
			f"""select sii.item_code, sii.item_name, sum(sii.stock_qty) qty,
				sum(sii.base_net_amount) sales, sum(sii.incoming_rate * sii.stock_qty) cost
			{month_lines} and si.is_return = 0 and sii.incoming_rate > 0
				and sii.base_net_amount < sii.incoming_rate * sii.stock_qty
			group by sii.item_code, sii.item_name
			having qty > 0
			order by sum(sii.base_net_amount - sii.incoming_rate * sii.stock_qty) asc limit 10"""
		)
	]

	cash_cond = gl_cond + """ and acc.account_type in ('Cash', 'Bank')
		and gle.posting_date between %(from_date)s and %(to_date)s
		and not (gle.voucher_type = 'Payment Entry' and gle.voucher_no in (
			select name from `tabPayment Entry` where payment_type = 'Internal Transfer'))"""
	cash = ctx.sql(
		f"""select coalesce(sum(gle.debit), 0) money_in, coalesce(sum(gle.credit), 0) money_out
		from `tabGL Entry` gle join `tabAccount` acc on acc.name = gle.account
		where {cash_cond}"""
	)[0]

	tax_on_sales = ctx.scalar(
		f"""select sum(si.base_total_taxes_and_charges) from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.posting_date between %(from_date)s and %(to_date)s"""
	)
	tax_on_purchases = ctx.scalar(
		f"""select sum(pi.base_total_taxes_and_charges) from `tabPurchase Invoice` pi
		where {ctx.doc_cond('pi')} and pi.posting_date between %(from_date)s and %(to_date)s"""
	)

	return {
		"sales_vs_purchase": {
			"labels": sales_trend["labels"],
			"sales": sales_trend["values"],
			"purchase": purchase_trend["values"],
			"unit": sales_trend["unit"],
		},
		"margin_by_category": margin_by_category,
		"expenses": top_n_with_other(expenses, 4),
		"dues_ageing": {"labels": ["0–30", "31–60", "61–90", "90+"], "values": dues},
		"top_profit_items": top_profit,
		"below_cost": below_cost,
		"cash_flow": {
			"in": flt(cash.money_in),
			"out": flt(cash.money_out),
			"net": flt(cash.money_in) - flt(cash.money_out),
		},
		"gst": {
			"collected": tax_on_sales,
			"paid": tax_on_purchases,
			"payable": tax_on_sales - tax_on_purchases,
		},
	}


def _parties(ctx):
	new_rows = frappe.db.sql(
		"""select date(creation) day, count(*) n from `tabCustomer`
		where date(creation) between %s and %s group by date(creation)""",
		(ctx.from_date, ctx.to_date),
		as_dict=True,
	)
	new_customers = bucket_values(ctx.from_date, ctx.to_date, {r.day: r.n for r in new_rows})

	groups = frappe.db.sql(
		"""select customer_group label, count(*) value from `tabCustomer`
		where disabled = 0 group by customer_group""",
		as_dict=True,
	)

	payable = ctx.sql(
		f"""select pi.supplier_name label, sum({outstanding('pi')}) value
		from `tabPurchase Invoice` pi
		where {ctx.doc_cond('pi')} and pi.outstanding_amount > 0
		group by pi.supplier, pi.supplier_name
		order by value desc limit 5"""
	)

	to_chase = ctx.sql(
		f"""select si.customer_name customer, sum({outstanding('si')}) amount,
			max(datediff(%(today)s, si.due_date)) days
		from `tabSales Invoice` si
		where {ctx.doc_cond('si')} and si.outstanding_amount > 0 and si.due_date < %(today)s
		group by si.customer, si.customer_name
		order by amount desc limit 10"""
	)

	due_week = ctx.sql(
		f"""select pi.supplier_name supplier, sum({outstanding('pi')}) amount,
			min(pi.due_date) due_date
		from `tabPurchase Invoice` pi
		where {ctx.doc_cond('pi')} and pi.outstanding_amount > 0 and pi.due_date <= %(week_end)s
		group by pi.supplier, pi.supplier_name
		order by due_date asc limit 10""",
		{"week_end": add_days(ctx.today, 7)},
	)
	for r in due_week:
		r.overdue = getdate(r.due_date) < ctx.today

	pending_pos = ctx.sql(
		f"""select po.name, po.supplier_name supplier, po.schedule_date expected, po.per_received
		from `tabPurchase Order` po
		where {ctx.doc_cond('po')} and po.status in ('To Receive and Bill', 'To Receive')
		order by po.schedule_date asc limit 10"""
	)
	for r in pending_pos:
		r.days_late = max(date_diff(ctx.today, r.expected), 0) if r.expected else 0

	return {
		"new_customers": new_customers,
		"customer_types": top_n_with_other(groups, 3),
		"top_suppliers": top_suppliers(ctx, 5),
		"payable": payable,
		"to_chase": to_chase,
		"due_this_week": due_week,
		"pending_pos": pending_pos,
	}
