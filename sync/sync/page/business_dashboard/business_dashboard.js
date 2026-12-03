// Copyright (c) 2026, RamjanAli Lal and contributors
// For license information, please see license.txt

frappe.pages["business-dashboard"].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Business Dashboard"),
		single_column: true,
	});
	wrapper.business_dashboard = new BusinessDashboard(wrapper);
};

const BD_API = "sync.sync.page.business_dashboard.business_dashboard";
const BD_COLORS = ["#2f6fe4", "#17a673", "#e3a02f", "#dc5a52", "#8e6fd8", "#64748b"];
const BD_PERIODS = [
	{ value: "today", label: __("Today"), compare: __("vs yesterday") },
	{ value: "yesterday", label: __("Yesterday"), compare: __("vs day before") },
	{ value: "last_7_days", label: __("Last 7 days"), compare: __("vs previous 7 days") },
	{ value: "last_30_days", label: __("Last 30 days"), compare: __("vs previous 30 days") },
	{ value: "this_month", label: __("This month"), compare: __("vs same days last month") },
	{ value: "last_month", label: __("Last month"), compare: __("vs month before") },
	{ value: "this_quarter", label: __("This quarter"), compare: __("vs last quarter") },
	{ value: "this_fiscal_year", label: __("This financial year"), compare: __("vs last year") },
	{ value: "custom", label: __("Custom range"), compare: __("vs previous period") },
];
const BD_VIEWS = [
	{ key: "overview", label: __("Overview"), icon: "▦" },
	{ key: "sales", label: __("Sales"), icon: "🧾" },
	{ key: "stock", label: __("Stock"), icon: "📦" },
	{ key: "profit", label: __("Profit & Accounts"), icon: "📒" },
	{ key: "parties", label: __("Customers & Suppliers"), icon: "👥" },
];

class BusinessDashboard {
	constructor(wrapper) {
		this.wrapper = wrapper;
		this.page = wrapper.page;
		this.view = localStorage.getItem("bd_view") || "overview";
		if (!BD_VIEWS.some((v) => v.key === this.view)) this.view = "overview";
		this.shop = "";
		this.period = localStorage.getItem("bd_period") || "this_month";
		if (!BD_PERIODS.some((p) => p.value === this.period)) this.period = "this_month";
		this.from_date = localStorage.getItem("bd_from") || "";
		this.to_date = localStorage.getItem("bd_to") || "";
		if (this.period === "custom" && !(this.from_date && this.to_date)) this.period = "this_month";
		this.hidden = localStorage.getItem("bd_hide") === "1";
		this.cache = {};
		this.symbol = "₹";

		this.$root = $(`<div class="bd-root">
			<div class="bd-tabs"></div>
			<div class="bd-note"></div>
			<div class="bd-view"></div>
		</div>`).appendTo(this.page.main);
		this.$view = this.$root.find(".bd-view");
		this.render_tabs();
		this.setup_actions();
		this.$root.toggleClass("bd-hide", this.hidden);

		frappe.call(`${BD_API}.get_filters`).then((r) => {
			const f = r.message || {};
			if (f.currency && window.get_currency_symbol) {
				this.symbol = get_currency_symbol(f.currency) || f.currency;
			}
			this.setup_period_filter();
			this.setup_shop_filter(f.shops || []);
			this.load();
		});
	}

	// ---- page chrome -------------------------------------------------------
	setup_shop_filter(shops) {
		this.shop_field = this.page.add_field({
			fieldname: "shop",
			label: __("Shop"),
			fieldtype: "Select",
			options: [{ label: __("All shops"), value: "" }].concat(
				shops.map((s) => ({ label: s, value: s }))
			),
			change: () => {
				this.shop = this.shop_field.get_value() || "";
				this.load();
			},
		});
	}

	setup_period_filter() {
		this.period_field = this.page.add_field({
			fieldname: "period",
			label: __("Period"),
			fieldtype: "Select",
			options: BD_PERIODS.map((p) => ({ label: p.label, value: p.value })),
			default: this.period,
			change: () => {
				const value = this.period_field.get_value();
				if (!value || value === this.period) return;
				this.period = value;
				localStorage.setItem("bd_period", value);
				// Custom keeps the dates on screen; presets are resolved by the server.
				if (value !== "custom") this.load();
				else if (this.from_date && this.to_date) this.load();
			},
		});
		const date_field = (fieldname, label) =>
			this.page.add_field({
				fieldname,
				label,
				fieldtype: "Date",
				default: this[fieldname] || undefined,
				change: () => {
					const value = this[`${fieldname}_field`].get_value() || "";
					if (value === this[fieldname]) return; // set by us after a load
					this[fieldname] = value;
					if (!this.from_date || !this.to_date) return;
					if (this.from_date > this.to_date) {
						frappe.show_alert({ message: __("From Date cannot be after To Date"), indicator: "orange" });
						return;
					}
					localStorage.setItem("bd_from", this.from_date);
					localStorage.setItem("bd_to", this.to_date);
					this.period = "custom";
					localStorage.setItem("bd_period", "custom");
					this.period_field.set_value("custom");
					this.load();
				},
			});
		this.from_date_field = date_field("from_date", __("From Date"));
		this.to_date_field = date_field("to_date", __("To Date"));
	}

	/** Show the range the server actually used in the date fields, without reloading. */
	sync_dates(meta) {
		if (!meta.from_date || !this.from_date_field) return;
		this.from_date = meta.from_date;
		this.to_date = meta.to_date;
		this.from_date_field.set_value(meta.from_date);
		this.to_date_field.set_value(meta.to_date);
	}

	period_label() {
		const meta = this.meta || {};
		if (this.period === "custom" && meta.from_date) {
			return meta.from_date === meta.to_date
				? frappe.datetime.str_to_user(meta.from_date)
				: `${frappe.datetime.str_to_user(meta.from_date)} – ${frappe.datetime.str_to_user(meta.to_date)}`;
		}
		return (BD_PERIODS.find((p) => p.value === this.period) || {}).label || "";
	}

	compare_label() {
		const meta = this.meta || {};
		const p = BD_PERIODS.find((p) => p.value === this.period) || {};
		const range = meta.prev_from
			? `${frappe.datetime.str_to_user(meta.prev_from)} – ${frappe.datetime.str_to_user(meta.prev_to)}`
			: "";
		return `<span title="${this.esc(range)}">${p.compare || ""}</span>`;
	}

	/** Card title with the period it covers. */
	pt(title) {
		return `${title} <span class="bd-period">· ${this.esc(this.period_label())}</span>`;
	}

	trend_unit(unit) {
		return { day: __("daily"), week: __("weekly"), month: __("monthly") }[unit] || "";
	}

	setup_actions() {
		const label = () => (this.hidden ? __("Show numbers") : __("Hide sensitive numbers"));
		this.page.set_secondary_action(label(), () => {
			this.hidden = !this.hidden;
			localStorage.setItem("bd_hide", this.hidden ? "1" : "0");
			this.$root.toggleClass("bd-hide", this.hidden);
			this.page.btn_secondary.text(label());
		});
		this.page.add_menu_item(__("Refresh"), () => {
			this.cache = {};
			this.load();
		});
		this.page.add_menu_item(__("Dashboard Settings"), () =>
			frappe.set_route("Form", "Business Dashboard Setting")
		);
	}

	render_tabs() {
		const $tabs = this.$root.find(".bd-tabs").empty();
		BD_VIEWS.forEach((v) => {
			$(`<button class="bd-tab ${v.key === this.view ? "active" : ""}">
				<span class="bd-tab-icon">${v.icon}</span>${v.label}</button>`)
				.on("click", () => {
					this.view = v.key;
					localStorage.setItem("bd_view", v.key);
					this.render_tabs();
					this.load();
				})
				.appendTo($tabs);
		});
	}

	load() {
		const custom = this.period === "custom";
		const key = [this.view, this.shop, this.period, custom ? this.from_date : "", custom ? this.to_date : ""].join("|");
		if (this.cache[key]) return this.render(this.cache[key]);

		this.$view.html(`<div class="bd-loading">${__("Loading…")}</div>`);
		const view = this.view;
		frappe
			.call({
				method: `${BD_API}.get_dashboard_data`,
				args: {
					view,
					shop: this.shop,
					period: this.period,
					from_date: custom ? this.from_date : null,
					to_date: custom ? this.to_date : null,
				},
			})
			.then((r) => {
				this.cache[key] = r.message;
				if (view === this.view) this.render(r.message);
			})
			.catch(() => this.$view.html(`<div class="bd-loading">${__("Could not load data.")}</div>`));
	}

	render(data) {
		const meta = data.meta || {};
		this.meta = meta;
		this.sync_dates(meta);
		this.page.set_title_sub(
			`<span class="text-muted small">${frappe.utils.escape_html(meta.company || "")} · ${__(
				"as of"
			)} ${frappe.datetime.str_to_user(meta.as_of)}</span>`
		);
		this.$root
			.find(".bd-note")
			.html(meta.stock_note ? `<div class="bd-alert">${frappe.utils.escape_html(meta.stock_note)}</div>` : "");
		this.$view.html(this[`view_${this.view}`](data));
		if (this.view === "overview") this.bind_slow_moving(data);
	}

	// ---- formatting --------------------------------------------------------
	num(v, digits = 0) {
		return Number(v || 0).toLocaleString("en-IN", { maximumFractionDigits: digits });
	}

	/** ₹ 84,500 · ₹ 18.6 L · ₹ 1.25 Cr */
	amount(v) {
		v = Number(v || 0);
		const sign = v < 0 ? "−" : "";
		const a = Math.abs(v);
		let s;
		if (a >= 1e7) s = `${(a / 1e7).toFixed(2)} Cr`;
		else if (a >= 1e5) s = `${(a / 1e5).toFixed(1)} L`;
		else s = this.num(a);
		return `${sign}${this.symbol} ${s}`;
	}

	money(v, cls = "") {
		return `<span class="bd-money ${cls}">${this.amount(v)}</span>`;
	}

	esc(s) {
		return frappe.utils.escape_html(s == null ? "" : String(s));
	}

	change(pct, { suffix = "%", invert = false, text = "" } = {}) {
		if (pct === null || pct === undefined) return `<span class="text-muted">${text ? "" : "—"}</span>`;
		const up = pct >= 0;
		const good = invert ? !up : up;
		return `<span class="${good ? "bd-good" : "bd-bad"}">${up ? "▲" : "▼"} ${this.num(Math.abs(pct), 1)}${suffix}</span> ${text}`;
	}

	// ---- building blocks ---------------------------------------------------
	card(title, body, { note = "", cls = "" } = {}) {
		return `<div class="bd-card ${cls}">
			<div class="bd-card-head"><div class="bd-card-title">${title}</div>
			${note ? `<div class="bd-card-note">${note}</div>` : ""}</div>
			${body}</div>`;
	}

	kpi(label, value, sub = "") {
		return `<div class="bd-card bd-kpi"><div class="bd-card-title">${label}</div>
			<div class="bd-kpi-value">${value}</div><div class="bd-kpi-sub">${sub}</div></div>`;
	}

	empty(msg = __("No data yet")) {
		return `<div class="bd-empty">${msg}</div>`;
	}

	bars(labels, series, { colors = BD_COLORS, fmt = (v) => this.amount(v), height = 170 } = {}) {
		const all = series.flat();
		const max = Math.max(...all, 0);
		if (!max) return this.empty();
		const cols = labels
			.map((label, i) => {
				const bars = series
					.map((s, j) => {
						const h = Math.max((s[i] / max) * 100, s[i] > 0 ? 1 : 0);
						return `<div class="bd-bar" style="height:${h}%;background:${colors[j]}"
							title="${this.esc(label)}: ${this.esc(fmt(s[i]))}"></div>`;
					})
					.join("");
				// Thin out axis labels when there are many bars; tooltips keep the full label.
				const step = Math.ceil(labels.length / 12);
				const show = i % step === 0;
				return `<div class="bd-bar-col"><div class="bd-bar-track">${bars}</div>
					<div class="bd-bar-label">${show ? this.esc(label) : "&nbsp;"}</div></div>`;
			})
			.join("");
		return `<div class="bd-bars bd-sensitive-chart" style="height:${height}px">${cols}</div>`;
	}

	pie(items, { donut = true, fmt = null } = {}) {
		const total = items.reduce((a, b) => a + b.value, 0);
		if (!total) return this.empty();
		const r = donut ? 15.9 : 10.5;
		const width = donut ? 6.5 : 21;
		const C = 2 * Math.PI * r;
		let offset = 0;
		const arcs = items
			.map((it, i) => {
				const len = (it.value / total) * C;
				const arc = `<circle cx="21" cy="21" r="${r}" fill="none" stroke="${BD_COLORS[i % BD_COLORS.length]}"
					stroke-width="${width}" stroke-dasharray="${len} ${C - len}" stroke-dashoffset="${-offset}"
					transform="rotate(-90 21 21)"><title>${this.esc(it.label)}</title></circle>`;
				offset += len;
				return arc;
			})
			.join("");
		const legend = items
			.map(
				(it, i) => `<div class="bd-legend-row" title="${fmt ? this.esc(fmt(it.value)) : ""}">
				<span class="bd-dot" style="background:${BD_COLORS[i % BD_COLORS.length]}"></span>
				<span>${this.esc(it.label)}</span> <b>${Math.round((it.value / total) * 100)}%</b></div>`
			)
			.join("");
		return `<div class="bd-pie"><svg viewBox="0 0 42 42">${arcs}</svg><div class="bd-legend">${legend}</div></div>`;
	}

	progress(rows, fmt) {
		if (!rows.length) return this.empty();
		const max = Math.max(...rows.map((r) => r.value), 0) || 1;
		return rows
			.map(
				(r) => `<div class="bd-prog">
				<div class="bd-prog-head"><span>${this.esc(r.label)}</span><b>${fmt(r)}</b></div>
				<div class="bd-prog-track"><div class="bd-prog-fill" style="width:${Math.max(
					(r.value / max) * 100,
					1
				)}%"></div></div></div>`
			)
			.join("");
	}

	kv(rows) {
		return `<div class="bd-kv">${rows
			.map(([k, v, cls]) => `<div class="bd-kv-row"><span>${k}</span><b class="${cls || ""}">${v}</b></div>`)
			.join("")}</div>`;
	}

	table(headers, rows, footer = "") {
		if (!rows.length) return this.empty(__("Nothing here"));
		return `<table class="bd-table"><thead><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
			<tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>
			${footer ? `<div class="bd-foot">${footer}</div>` : ""}`;
	}

	pill(text, level) {
		return `<span class="bd-pill bd-pill-${level}">${text}</span>`;
	}

	link(text, route) {
		return `<a href="/app/${route}" class="bd-link">${text}</a>`;
	}

	// ---- views -------------------------------------------------------------
	view_overview(d) {
		const k = d.kpis;
		const t = d.target;
		let target;
		if (t.target) {
			const pct = Math.min((t.achieved / t.target) * 100, 100);
			target = this.card(
				__("Monthly sales target"),
				`<div class="bd-target">
					<div><b>${Math.round((t.achieved / t.target) * 100)}%</b> ${__("achieved")}</div>
					<div class="bd-target-need">${
						t.need_per_day
							? `${__("Need")} ${this.money(t.need_per_day)} / ${__("day")}`
							: `<span class="bd-good">${__("Target reached")}</span>`
					}</div></div>
				<div class="bd-prog-track bd-target-track"><div class="bd-prog-fill bd-blue" style="width:${pct}%"></div></div>`,
				{
					note: `${this.money(t.achieved)} ${__("of")} ${this.money(t.target)} · ${t.days_left} ${__(
						"days left"
					)}`,
				}
			);
		} else {
			target = this.card(
				__("Monthly sales target"),
				`<div class="text-muted">${__("No target set.")} ${this.link(
					__("Set one in Dashboard Settings"),
					"business-dashboard-setting"
				)}</div>`
			);
		}

		const kpis = [
			this.kpi(
				this.pt(__("Sales")),
				this.money(k.period_sales),
				`${this.change(k.period_change)} ${this.compare_label()} · ${this.num(k.period_invoices)} ${__(
					"invoices"
				)}`
			),
			this.period === "today"
				? ""
				: this.kpi(
						__("Today's sales"),
						this.money(k.today_sales),
						`${this.change(k.today_change)} ${__("vs yesterday")} · ${k.today_invoices} ${__("invoices")}`
				  ),
			this.kpi(
				this.pt(__("Profit")),
				this.money(k.profit),
				k.margin === null
					? ""
					: `<span class="bd-good">${this.num(k.margin, 1)}% ${__("margin")}</span> · ${this.change(
							k.margin_change,
							{ suffix: " pts" }
					  )}`
			),
			this.kpi(
				__("Stock value (at cost)"),
				this.money(k.stock_value),
				k.retail_value ? `${__("Retail value")} ${this.money(k.retail_value)}` : ""
			),
			this.kpi(__("Customers"), this.num(k.customers), `+${this.num(k.new_customers)} ${__("new in period")}`),
			this.kpi(
				__("Items in stock"),
				this.num(k.items_in_stock),
				`${this.num(k.units_on_hand)} ${__("units on hand")} · ${k.out_of_stock} ${__("out of stock")}`
			),
			this.kpi(this.pt(__("Units sold")), this.num(k.units_sold), `${__("Avg bill")} ${this.money(k.avg_bill)}`),
		].join("");

		const slow_days = d.slow_days;
		const day_options = [slow_days, 45, 60, 90].filter((v, i, a) => a.indexOf(v) === i && v >= slow_days);
		const categories = [...new Set(d.slow_moving.map((r) => r.category))].sort();
		const slow = this.card(
			__("Slow-moving stock – not sold recently"),
			`<div class="bd-slow-table"></div>`,
			{
				note: `<select class="bd-select bd-slow-days">${day_options
					.map((v) => `<option value="${v}">${__("All {0}+ days", [v])}</option>`)
					.join("")}</select>
				<select class="bd-select bd-slow-cat"><option value="">${__("All categories")}</option>${categories
					.map((c) => `<option>${this.esc(c)}</option>`)
					.join("")}</select>`,
				cls: "bd-span-2",
			}
		);

		const m = d.money;
		const a = d.actions;
		return `
			${target}
			<div class="bd-grid bd-grid-kpi">${kpis}</div>
			<div class="bd-grid bd-grid-2">
				${this.card(__("Sales – last 12 months"), this.bars(d.sales_12m.labels, [d.sales_12m.values]), {
					note: this.symbol,
				})}
				${this.card(
					this.pt(__("Top selling items")),
					this.progress(d.top_items, (r) => `${this.num(r.value)} ${this.esc(r.uom || "")}`)
				)}
				${slow}
				${this.card(
					__("Money to watch"),
					this.kv([
						[__("Customers owe you"), this.money(m.receivable)],
						[__("You owe suppliers"), this.money(m.payable)],
						[__("Cash & bank balance"), this.money(m.cash_bank)],
						[
							__("Overdue invoices"),
							this.link(m.overdue_invoices, "sales-invoice?status=Overdue"),
							m.overdue_invoices ? "bd-bad" : "",
						],
					])
				)}
				${this.card(
					__("Needs action"),
					this.kv([
						[__("Low stock items (reorder)"), a.low_stock, a.low_stock ? "bd-bad" : ""],
						[__("Purchase orders pending"), this.link(a.pending_pos, "purchase-order?status=To%20Receive%20and%20Bill")],
						[__("Unposted journal entries"), this.link(a.draft_journals, "journal-entry?docstatus=0")],
						[`${__("Best supplier")} <span class="bd-period">· ${this.esc(this.period_label())}</span>`, this.esc(a.best_supplier || "—")],
					])
				)}
				${this.card(this.pt(__("Sales by category")), this.pie(d.sales_by_category, { fmt: (v) => this.amount(v) }))}
				${this.card(
					this.pt(__("Sales vs purchase")),
					this.bars(d.sales_vs_purchase.labels, [d.sales_vs_purchase.sales, d.sales_vs_purchase.purchase], {
						colors: [BD_COLORS[0], BD_COLORS[2]],
					}),
					{
						note: `${this.symbol} ${this.trend_unit(d.sales_vs_purchase.unit)} · ${__(
							"blue sales, orange purchase"
						)}`,
					}
				)}
			</div>`;
	}

	bind_slow_moving(d) {
		const $card = this.$view.find(".bd-slow-table").closest(".bd-card");
		const render = () => {
			const days = Number($card.find(".bd-slow-days").val());
			const cat = $card.find(".bd-slow-cat").val();
			const rows = d.slow_moving.filter((r) => r.days >= days && (!cat || r.category === cat));
			const total = rows.reduce((a, r) => a + r.value, 0);
			$card.find(".bd-slow-table").html(
				this.table(
					[__("Item"), __("Category"), __("Qty"), __("Days unsold"), __("Stock value"), __("Suggestion")],
					rows.slice(0, 50).map((r) => [
						this.link(this.esc(r.item), `item/${encodeURIComponent(r.item_code)}`),
						this.esc(r.category),
						`${this.num(r.qty)} ${this.esc(r.uom || "")}`,
						this.pill(`${r.days} ${__("days")}${r.never_sold ? " *" : ""}`, r.days >= 45 ? "red" : "amber"),
						this.money(r.value),
						r.days >= 45 ? __("Discount / return") : __("Promote"),
					]),
					`${rows.length} ${__("items")} · ${this.money(total)} ${__("blocked in unsold stock")}${
						rows.some((r) => r.never_sold) ? ` · * ${__("never sold, counted from first receipt")}` : ""
					}`
				)
			);
		};
		$card.find("select").on("change", render);
		render();
	}

	view_sales(d) {
		const rd = d.returns_discounts;
		const pct = (v) => (v === null ? "" : ` · ${this.num(v, 1)}%`);
		return `<div class="bd-grid bd-grid-3">
			${this.card(this.pt(__("Sales trend")), this.bars(d.trend.labels, [d.trend.values]), {
				note: `${this.symbol} ${this.trend_unit(d.trend.unit)}`,
			})}
			${this.card(this.pt(__("Sales by shop")), this.pie(d.by_shop, { donut: false, fmt: (v) => this.amount(v) }))}
			${this.card(this.pt(__("Payment mode")), this.pie(d.payment_modes, { fmt: (v) => this.amount(v) }))}
			${this.card(this.pt(__("Top 5 customers")), this.progress(d.top_customers, (r) => this.money(r.value)))}
			${this.card(
				__("Average sales by weekday"),
				this.bars(d.weekday_avg.labels, [d.weekday_avg.values]),
				{
					note: `${this.symbol} · ${frappe.datetime.str_to_user(d.weekday_avg.from_date)} – ${frappe.datetime.str_to_user(
						d.weekday_avg.to_date
					)}`,
				}
			)}
			${this.card(
				this.pt(__("Returns & discounts")),
				this.kv([
					[__("Sales returns"), `${this.money(rd.returns)}${pct(rd.returns_pct)}`],
					[__("Discounts given"), `${this.money(rd.discounts)}${pct(rd.discounts_pct)}`],
					[
						`${__("Discount trend")} ${this.compare_label()}`,
						this.change(rd.discount_trend, { suffix: " pts", invert: true }),
					],
				])
			)}
			${this.card(
				__("Regular customers who stopped buying (60+ days)"),
				this.table(
					[__("Customer"), __("Last bought"), __("Usual / month")],
					d.stopped_customers.map((r) => [
						this.esc(r.customer_name),
						`${r.days} ${__("days ago")}`,
						this.money(r.usual),
					]),
					d.stopped_customers.length ? __("Call them or send an offer.") : ""
				)
			)}
		</div>`;
	}

	view_stock(d) {
		const p = d.problems;
		return `<div class="bd-note-stock">${__("Stock shows the position as of today; the period filter does not apply here.")}</div>
		<div class="bd-grid bd-grid-3">
			${this.card(__("Stock value by category"), this.pie(d.value_by_category, { fmt: (v) => this.amount(v) }))}
			${this.card(__("Stock ageing"), this.bars(d.ageing.labels, [d.ageing.values]), {
				note: `${__("days since received")} · ${this.symbol}`,
			})}
			${this.card(__("Fast vs slow movers"), this.pie(d.movers, { donut: false, fmt: (v) => `${v} items` }))}
			${this.card(
				__("Low stock – reorder soon"),
				this.progress(
					d.low_stock.map((r) => ({ ...r, label: r.item, value: r.qty })),
					(r) => `${this.num(r.qty)} ${__("left")}${r.days_cover !== null ? ` · ${r.days_cover}d` : ""}`
				)
			)}
			${this.card(
				__("Reorder list – suggested quantity"),
				this.table(
					[__("Item"), __("Left"), __("Sells / day"), __("Order")],
					d.reorder.map((r) => [
						this.esc(r.item),
						this.pill(this.num(r.qty), r.qty < r.daily * 3 ? "red" : "amber"),
						this.num(r.daily, 1),
						`<b>${this.num(r.order)}</b>`,
					]),
					d.reorder.length ? __("Order = about {0} days of sales.", [d.reorder_days]) : ""
				)
			)}
			${this.card(
				__("Stock problems"),
				this.kv([
					[__("Out of stock items"), p.out_of_stock, p.out_of_stock ? "bd-bad" : ""],
					[__("Estimated lost sales / month"), this.money(p.lost_sales), p.lost_sales ? "bd-bad" : ""],
					[__("Dead stock ({0}+ days unsold)", [p.dead_days]), `${p.dead_items} ${__("items")}`],
					[__("Money blocked in dead stock"), this.money(p.dead_value)],
					[__("Rate rose from supplier (30 days)"), `${p.rate_rose} ${__("items")}`],
				])
			)}
		</div>`;
	}

	view_profit(d) {
		const cf = d.cash_flow;
		const g = d.gst;
		return `<div class="bd-grid bd-grid-3">
			${this.card(
				this.pt(__("Sales vs purchase")),
				this.bars(d.sales_vs_purchase.labels, [d.sales_vs_purchase.sales, d.sales_vs_purchase.purchase], {
					colors: [BD_COLORS[0], BD_COLORS[2]],
				}),
				{
					note: `${this.symbol} ${this.trend_unit(d.sales_vs_purchase.unit)} · ${__(
						"blue sales, orange purchase"
					)}`,
				}
			)}
			${this.card(
				this.pt(__("Profit margin by category")),
				this.progress(
					d.margin_by_category.map((r) => ({ ...r, value: Math.max(r.value, 0), raw: r.value })),
					(r) => `<span class="${r.raw < 0 ? "bd-bad" : ""}">${this.num(r.raw, 1)}%</span>`
				)
			)}
			${this.card(this.pt(__("Expense breakdown")), this.pie(d.expenses, { fmt: (v) => this.amount(v) }))}
			${this.card(`${__("Customer dues ageing")} <span class="bd-period">· ${__("as of today")}</span>`, this.bars(d.dues_ageing.labels, [d.dues_ageing.values]), {
				note: `${__("days")} · ${this.symbol}`,
			})}
			${this.card(this.pt(__("Top items by profit")), this.progress(d.top_profit_items, (r) => this.money(r.value)))}
			${this.card(
				this.pt(__("Items sold below cost")),
				this.table(
					[__("Item"), __("Cost"), __("Sold at"), __("Loss")],
					d.below_cost.map((r) => [
						this.esc(r.item),
						this.money(r.cost),
						this.money(r.sold_at),
						this.money(r.loss, "bd-bad"),
					])
				)
			)}
			${this.card(
				this.pt(__("Cash flow")),
				this.kv([
					[__("Money in"), this.money(cf.in)],
					[__("Money out"), this.money(cf.out)],
					[__("Net"), `${cf.net >= 0 ? "+ " : ""}${this.money(cf.net)}`, cf.net >= 0 ? "bd-good" : "bd-bad"],
				])
			)}
			${this.card(
				this.pt(__("Tax / GST summary")),
				this.kv([
					[__("Collected on sales"), this.money(g.collected)],
					[__("Paid on purchases"), this.money(g.paid)],
					[__("Payable to government"), this.money(g.payable)],
				])
			)}
		</div>`;
	}

	view_parties(d) {
		return `<div class="bd-grid bd-grid-3">
			${this.card(
				this.pt(__("New customers")),
				this.bars(d.new_customers.labels, [d.new_customers.values], { fmt: (v) => this.num(v) }),
				{ note: this.trend_unit(d.new_customers.unit) }
			)}
			${this.card(__("Customer type"), this.pie(d.customer_types, { donut: false, fmt: (v) => `${v}` }))}
			${this.card(this.pt(__("Top suppliers by purchase")), this.progress(d.top_suppliers, (r) => this.money(r.value)))}
			${this.card(__("Amount payable to suppliers"), this.progress(d.payable, (r) => this.money(r.value)))}
			${this.card(
				__("Customers to chase (overdue)"),
				this.table(
					[__("Customer"), __("Overdue"), __("Days")],
					d.to_chase.map((r) => [
						this.esc(r.customer),
						this.money(r.amount),
						this.pill(r.days, r.days > 45 ? "red" : "amber"),
					])
				)
			)}
			${this.card(
				__("Supplier payments due this week"),
				this.table(
					[__("Supplier"), __("Amount"), __("Due")],
					d.due_this_week.map((r) => [
						this.esc(r.supplier),
						this.money(r.amount),
						r.overdue
							? this.pill(frappe.datetime.str_to_user(r.due_date), "red")
							: frappe.datetime.str_to_user(r.due_date),
					])
				)
			)}
			${this.card(
				__("Pending purchase orders"),
				this.table(
					[__("Supplier"), __("Expected"), __("Status")],
					d.pending_pos.map((r) => [
						this.link(this.esc(r.supplier), `purchase-order/${encodeURIComponent(r.name)}`),
						r.expected ? frappe.datetime.str_to_user(r.expected) : "—",
						r.days_late
							? this.pill(__("{0} days late", [r.days_late]), "red")
							: this.pill(__("On time"), "gray"),
					])
				)
			)}
		</div>`;
	}
}
