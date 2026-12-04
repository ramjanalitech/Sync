// Copyright (c) 2026, RamjanAli Lal and contributors
// For license information, please see license.txt

frappe.pages["power-bi"].on_page_load = function (wrapper) {
	frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Power-BI"),
		single_column: true,
	});
	wrapper.pbi = new PowerBIReport(wrapper);
};

frappe.pages["power-bi"].on_page_show = function (wrapper) {
	if (wrapper.pbi) wrapper.pbi.redraw();
};

const PBI_API = "sync.sync.page.power_bi.power_bi";
const PBI_FILTERS_API = "sync.sync.page.business_dashboard.business_dashboard.get_filters";
const PBI_COLORS = ["#118DFF", "#12239E", "#E66C37", "#6B007B", "#E044A7", "#744EC2", "#D9B300", "#D64550", "#197278", "#1AAB40"];
const PBI_GOOD = "#1AAB40";
const PBI_BAD = "#D64550";
const PBI_PAGES = [
	{ key: "summary", label: __("Executive Summary") },
	{ key: "sales", label: __("Sales Analysis") },
	{ key: "products", label: __("Products & Inventory") },
	{ key: "finance", label: __("Finance") },
	{ key: "customers", label: __("Customers & Suppliers") },
];
const PBI_PERIODS = [
	{ value: "today", label: __("Today"), short: __("Today"), compare: __("vs yesterday") },
	{ value: "yesterday", label: __("Yesterday"), short: __("Yesterday"), compare: __("vs day before") },
	{ value: "last_7_days", label: __("Last 7 days"), short: "7D", compare: __("vs previous 7 days") },
	{ value: "last_30_days", label: __("Last 30 days"), short: "30D", compare: __("vs previous 30 days") },
	{ value: "this_month", label: __("This month"), short: "MTD", compare: __("vs same days last month") },
	{ value: "last_month", label: __("Last month"), short: __("Last month"), compare: __("vs month before") },
	{ value: "this_quarter", label: __("This quarter"), short: "QTD", compare: __("vs last quarter") },
	{ value: "this_fiscal_year", label: __("This financial year"), short: "FYTD", compare: __("vs last year") },
	{ value: "custom", label: __("Custom range"), short: __("Custom"), compare: __("vs previous period") },
];
const PBI_CHAR = 6.1; // approx. px per character at 11px

class PowerBIReport {
	constructor(wrapper) {
		this.wrapper = wrapper;
		this.page = wrapper.page;
		this.page_key = localStorage.getItem("pbi_page") || "summary";
		if (!PBI_PAGES.some((p) => p.key === this.page_key)) this.page_key = "summary";
		this.shop = localStorage.getItem("pbi_shop") || "";
		this.period = localStorage.getItem("pbi_period") || "this_month";
		if (!PBI_PERIODS.some((p) => p.value === this.period)) this.period = "this_month";
		this.from_date = localStorage.getItem("pbi_from") || "";
		this.to_date = localStorage.getItem("pbi_to") || "";
		if (this.period === "custom" && !(this.from_date && this.to_date)) this.period = "this_month";
		this.hidden = localStorage.getItem("pbi_hide") === "1";
		this.pane_open = localStorage.getItem("pbi_pane") !== "0";
		this.symbol = "₹";
		this.cache = {};
		this.legend_off = {}; // visual index -> Set of hidden series
		this.sort = {}; // visual index -> {key, dir}

		$(wrapper).find(".page-head").addClass("pbi-hidden-head");
		$(wrapper).closest(".page-container").addClass("pbi-page");
		this.build();

		frappe.call(PBI_FILTERS_API).then((r) => {
			const f = r.message || {};
			if (f.currency && window.get_currency_symbol) this.symbol = get_currency_symbol(f.currency) || f.currency;
			this.company = f.company || "";
			this.shops = f.shops || [];
			if (this.shop && !this.shops.includes(this.shop)) this.shop = "";
			this.render_slicers();
			this.load();
		});

		let t;
		$(window).on("resize.pbi", () => {
			clearTimeout(t);
			t = setTimeout(() => this.redraw(), 150);
		});
		$(document).on("keydown.pbi", (e) => {
			if (e.key === "Escape") this.close_focus();
		});
	}

	// ---- layout ------------------------------------------------------------
	build() {
		this.$root = $(`<div class="pbi-root">
			<div class="pbi-ribbon">
				<div class="pbi-brand">
					<span class="pbi-logo"><i></i><i></i><i></i></span>
					<div>
						<div class="pbi-report-title">${__("Power-BI")} <span class="pbi-report-sep">|</span>
							<span class="pbi-page-name"></span></div>
						<div class="pbi-report-sub"></div>
					</div>
				</div>
				<div class="pbi-ribbon-actions">
					<button class="pbi-rbtn" data-act="refresh" title="${__("Refresh data")}">⟳ <span>${__("Refresh")}</span></button>
					<button class="pbi-rbtn" data-act="hide"></button>
					<button class="pbi-rbtn" data-act="export" title="${__("Export all visuals on this page as CSV")}">⇩ <span>${__("Export")}</span></button>
					<button class="pbi-rbtn" data-act="full" title="${__("Full screen")}">⛶ <span>${__("Full screen")}</span></button>
					<button class="pbi-rbtn" data-act="settings" title="${__("Dashboard settings")}">⚙</button>
				</div>
			</div>
			<div class="pbi-body">
				<div class="pbi-canvas">
					<div class="pbi-slicers"></div>
					<div class="pbi-alert-slot"></div>
					<div class="pbi-grid"></div>
				</div>
				<div class="pbi-pane">
					<button class="pbi-pane-toggle" title="${__("Filters")}"></button>
					<div class="pbi-pane-body"></div>
				</div>
			</div>
			<div class="pbi-pages"></div>
			<div class="pbi-tip"></div>
		</div>`).appendTo(this.page.main);

		this.$grid = this.$root.find(".pbi-grid");
		this.$tip = this.$root.find(".pbi-tip");
		this.$root.toggleClass("pbi-hide", this.hidden).toggleClass("pbi-pane-closed", !this.pane_open);
		this.update_hide_button();
		this.render_pages();

		this.$root.on("click", ".pbi-rbtn", (e) => this.ribbon_action($(e.currentTarget).data("act")));
		this.$root.on("click", ".pbi-pane-toggle", () => {
			this.pane_open = !this.pane_open;
			localStorage.setItem("pbi_pane", this.pane_open ? "1" : "0");
			this.$root.toggleClass("pbi-pane-closed", !this.pane_open);
			this.redraw();
		});

		// Tooltips: any element with data-tip.
		this.$root.on("mousemove", "[data-tip]", (e) => {
			const html = $(e.currentTarget).attr("data-tip");
			const root = this.$root[0].getBoundingClientRect();
			this.$tip.html(html).addClass("show");
			const tw = this.$tip.outerWidth();
			const th = this.$tip.outerHeight();
			let x = e.clientX - root.left + 14;
			let y = e.clientY - root.top + 14;
			if (x + tw > root.width - 4) x = e.clientX - root.left - tw - 14;
			if (y + th > root.height - 4) y = e.clientY - root.top - th - 14;
			this.$tip.css({ left: x, top: y });
		});
		this.$root.on("mouseleave", "[data-tip]", () => this.$tip.removeClass("show"));

		// Visual header buttons, legend toggles, table sorting.
		this.$root.on("click", ".pbi-vbtn", (e) => {
			const $b = $(e.currentTarget);
			const idx = +$b.closest("[data-vi]").attr("data-vi");
			if ($b.data("act") === "focus") this.open_focus(idx);
			if ($b.data("act") === "csv") this.export_csv([this.data.visuals[idx]]);
		});
		this.$root.on("click", ".pbi-legend-item", (e) => {
			const $i = $(e.currentTarget);
			const idx = +$i.closest("[data-vi]").attr("data-vi");
			const s = +$i.data("s");
			const off = (this.legend_off[idx] = this.legend_off[idx] || new Set());
			off.has(s) ? off.delete(s) : off.add(s);
			this.draw_visual(idx);
		});
		this.$root.on("click", ".pbi-table th[data-key]", (e) => {
			const $th = $(e.currentTarget);
			const idx = +$th.closest("[data-vi]").attr("data-vi");
			const key = $th.data("key");
			const cur = this.sort[idx];
			this.sort[idx] = { key, dir: cur && cur.key === key && cur.dir === "desc" ? "asc" : "desc" };
			this.draw_visual(idx);
		});
	}

	render_pages() {
		const $p = this.$root.find(".pbi-pages").empty();
		const i = PBI_PAGES.findIndex((p) => p.key === this.page_key);
		$p.append(`<span class="pbi-page-count">${__("Page {0} of {1}", [i + 1, PBI_PAGES.length])}</span>`);
		PBI_PAGES.forEach((p) => {
			$(`<button class="pbi-page-tab ${p.key === this.page_key ? "active" : ""}">${p.label}</button>`)
				.on("click", () => {
					if (p.key === this.page_key) return;
					this.page_key = p.key;
					localStorage.setItem("pbi_page", p.key);
					this.legend_off = {};
					this.sort = {};
					this.render_pages();
					this.load();
				})
				.appendTo($p);
		});
		this.$root.find(".pbi-page-name").text(PBI_PAGES[i].label);
	}

	render_slicers() {
		const $s = this.$root.find(".pbi-slicers").empty();
		const shop_opts = [`<option value="">${__("All shops")}</option>`]
			.concat(this.shops.map((s) => `<option value="${this.esc(s)}">${this.esc(s)}</option>`))
			.join("");
		$s.append(`<div class="pbi-slicer">
				<div class="pbi-slicer-title">${__("Shop")}</div>
				<select class="pbi-input pbi-shop">${shop_opts}</select>
			</div>
			<div class="pbi-slicer pbi-slicer-wide">
				<div class="pbi-slicer-title">${__("Period")}</div>
				<div class="pbi-chips">${PBI_PERIODS.filter((p) => p.value !== "custom")
					.map(
						(p) =>
							`<button class="pbi-chip" data-period="${p.value}" title="${this.esc(p.label)}">${p.short}</button>`
					)
					.join("")}</div>
			</div>
			<div class="pbi-slicer">
				<div class="pbi-slicer-title">${__("Date range")}</div>
				<div class="pbi-dates">
					<input type="date" class="pbi-input pbi-from" title="${__("From Date")}">
					<span>–</span>
					<input type="date" class="pbi-input pbi-to" title="${__("To Date")}">
				</div>
			</div>`);
		$s.find(".pbi-shop")
			.val(this.shop)
			.on("change", (e) => {
				this.shop = $(e.currentTarget).val() || "";
				localStorage.setItem("pbi_shop", this.shop);
				this.load();
			});
		$s.on("click", ".pbi-chip", (e) => this.set_period($(e.currentTarget).data("period")));
		$s.find(".pbi-from, .pbi-to").on("change", () => {
			const f = $s.find(".pbi-from").val();
			const t = $s.find(".pbi-to").val();
			if (!f || !t) return;
			if (f > t) {
				frappe.show_alert({ message: __("From Date cannot be after To Date"), indicator: "orange" });
				return;
			}
			this.from_date = f;
			this.to_date = t;
			localStorage.setItem("pbi_from", f);
			localStorage.setItem("pbi_to", t);
			this.set_period("custom");
		});
		this.mark_period();
	}

	set_period(value) {
		this.period = value;
		localStorage.setItem("pbi_period", value);
		this.mark_period();
		this.load();
	}

	mark_period() {
		this.$root.find(".pbi-chip").each((_i, el) => $(el).toggleClass("active", $(el).data("period") === this.period));
		this.$root.find(".pbi-dates").toggleClass("active", this.period === "custom");
	}

	ribbon_action(act) {
		if (act === "refresh") {
			this.cache = {};
			this.load();
		} else if (act === "hide") {
			this.hidden = !this.hidden;
			localStorage.setItem("pbi_hide", this.hidden ? "1" : "0");
			this.$root.toggleClass("pbi-hide", this.hidden);
			this.update_hide_button();
			this.redraw(); // tooltips carry formatted amounts
		} else if (act === "export") {
			if (this.data) this.export_csv(this.data.visuals);
		} else if (act === "full") {
			const el = this.$root[0];
			if (document.fullscreenElement) document.exitFullscreen();
			else if (el.requestFullscreen) el.requestFullscreen();
		} else if (act === "settings") {
			frappe.set_route("Form", "Business Dashboard Setting");
		}
	}

	update_hide_button() {
		this.$root
			.find('[data-act="hide"]')
			.html(this.hidden ? `◉ <span>${__("Show values")}</span>` : `◎ <span>${__("Hide values")}</span>`)
			.attr("title", __("Hide sensitive numbers"));
	}

	// ---- data --------------------------------------------------------------
	load() {
		const custom = this.period === "custom";
		const key = [this.page_key, this.shop, this.period, custom ? this.from_date : "", custom ? this.to_date : ""].join("|");
		if (this.cache[key]) return this.render(this.cache[key]);

		this.$grid.addClass("pbi-loading");
		if (!this.data) this.$grid.html(`<div class="pbi-empty-page">${__("Loading report…")}</div>`);
		const page = this.page_key;
		frappe
			.call({
				method: `${PBI_API}.get_report`,
				args: {
					page,
					shop: this.shop,
					period: this.period,
					from_date: custom ? this.from_date : null,
					to_date: custom ? this.to_date : null,
				},
			})
			.then((r) => {
				this.cache[key] = r.message;
				if (page === this.page_key) this.render(r.message);
			})
			.catch(() => {
				this.$grid.removeClass("pbi-loading");
				this.$grid.html(`<div class="pbi-empty-page">${__("Could not load the report.")}</div>`);
			});
	}

	render(data) {
		this.data = data;
		this.meta = data.meta || {};
		this.$grid.removeClass("pbi-loading");
		const m = this.meta;
		if (m.from_date) {
			this.$root.find(".pbi-from").val(m.from_date);
			this.$root.find(".pbi-to").val(m.to_date);
		}
		this.$root
			.find(".pbi-report-sub")
			.text(`${m.company || ""} · ${this.range_text(m.from_date, m.to_date)} · ${__("data as of")} ${this.d(m.as_of)}`);
		this.$root
			.find(".pbi-alert-slot")
			.html(m.stock_note ? `<div class="pbi-alert">${this.esc(m.stock_note)}</div>` : "");
		this.render_pane();

		const kpis = (data.kpis || []).map((k, i) => this.kpi_card(k, i)).join("");
		const visuals = (data.visuals || [])
			.map(
				(v, i) => `<div class="pbi-visual pbi-span-${v.span || 4} ${v.height ? "" : "pbi-auto"}" data-vi="${i}"
					style="${v.height ? `height:${v.height}px` : ""}">
					<div class="pbi-vhead">
						<div class="pbi-vtitle">${this.esc(v.title)}
							<span class="pbi-vscope">${v.period ? this.esc(this.period_label()) : __("as of today")}</span></div>
						<div class="pbi-vtools">
							<button class="pbi-vbtn" data-act="csv" title="${__("Export data")}">⇩</button>
							<button class="pbi-vbtn" data-act="focus" title="${__("Focus mode")}">⤢</button>
						</div>
					</div>
					<div class="pbi-vbody"></div>
				</div>`
			)
			.join("");
		this.$grid.html(`<div class="pbi-kpis">${kpis}</div>${visuals}`);
		this.redraw();
	}

	redraw() {
		if (!this.data || !this.$grid.is(":visible")) return;
		this.$grid.find(".pbi-kpi").each((i, el) => this.draw_spark(i, el));
		(this.data.visuals || []).forEach((_v, i) => this.draw_visual(i));
		if (this.focus_idx != null) this.open_focus(this.focus_idx);
	}

	draw_visual(idx) {
		const v = this.data.visuals[idx];
		const $card = this.$grid.find(`.pbi-visual[data-vi="${idx}"]`);
		const $body = $card.find(".pbi-vbody");
		const w = Math.floor($body.width());
		const h = v.height ? Math.floor($body.height()) : null;
		if (w < 40) return;
		$body.html(this.visual_html(v, idx, w, h));
	}

	visual_html(v, idx, w, h) {
		if (this.is_empty(v)) return `<div class="pbi-novalue">${__("No data for this selection")}</div>`;
		const fn = this[`v_${v.type}`];
		return fn ? fn.call(this, v, idx, w, h) : "";
	}

	is_empty(v) {
		const d = v.data;
		const any = (arr) => (arr || []).some((x) => Number(x) !== 0 && x != null);
		switch (v.type) {
			case "column":
			case "line":
				return !d.series.some((s) => any(s.values));
			case "combo":
				return !any(d.columns.values) && !any(d.line.values);
			case "pareto":
				return !any(d.values);
			case "bar":
			case "donut":
			case "treemap":
			case "funnel":
				return !(d || []).some((r) => Number(r.value) > 0);
			case "waterfall":
				return !d.some((r) => Number(r.value) !== 0);
			case "heatmap":
				return !d.values.some((r) => any(r));
			case "scatter":
				return !d.points.length;
			case "matrix":
			case "table":
				return !d.rows.length;
			default:
				return false;
		}
	}

	render_pane() {
		const m = this.meta;
		const p = PBI_PERIODS.find((x) => x.value === this.period) || {};
		const card = (title, value, extra = "") =>
			`<div class="pbi-fcard"><div class="pbi-fcard-title">${title}</div><div class="pbi-fcard-value">${value}</div>${extra}</div>`;
		this.$root.find(".pbi-pane-toggle").html(this.pane_open ? "›" : `‹ <span>${__("Filters")}</span>`);
		this.$root.find(".pbi-pane-body").html(`
			<div class="pbi-pane-head">${__("Filters")}</div>
			<div class="pbi-pane-group">${__("Filters on all pages")}</div>
			${card(__("Shop"), this.esc(this.shop || __("All shops")))}
			${card(
				__("Date"),
				`${this.esc(p.label || "")}<br><span class="pbi-muted">${this.range_text(m.from_date, m.to_date)}</span>`
			)}
			${card(
				__("Compared with"),
				`${this.esc(p.compare || "")}<br><span class="pbi-muted">${this.range_text(m.prev_from, m.prev_to)}</span>`
			)}
			<div class="pbi-pane-group">${__("Notes")}</div>
			${card(__("Amounts"), __("Net of tax, in company currency"))}
			${card(__("Stock & dues"), __("Current position, as of today"))}
			<button class="pbi-reset">${__("Reset filters")}</button>
		`);
		this.$root.find(".pbi-reset").on("click", () => {
			this.shop = "";
			localStorage.setItem("pbi_shop", "");
			this.$root.find(".pbi-shop").val("");
			this.set_period("this_month");
		});
	}

	// ---- focus mode & export ----------------------------------------------
	open_focus(idx) {
		this.focus_idx = idx;
		const v = this.data.visuals[idx];
		this.$root.find(".pbi-focus").remove();
		const $f = $(`<div class="pbi-focus" data-vi="${idx}">
			<div class="pbi-focus-bar">
				<button class="pbi-back">← ${__("Back to report")}</button>
				<div class="pbi-vtitle">${this.esc(v.title)} <span class="pbi-vscope">${
					v.period ? this.esc(this.period_label()) : __("as of today")
				}</span></div>
				<button class="pbi-vbtn" data-act="csv" title="${__("Export data")}">⇩ ${__("Export")}</button>
			</div>
			<div class="pbi-focus-chart"></div>
			<div class="pbi-focus-data"></div>
		</div>`).appendTo(this.$root.find(".pbi-body"));
		$f.find(".pbi-back").on("click", () => this.close_focus());
		const $c = $f.find(".pbi-focus-chart");
		const w = Math.floor($c.width());
		const tall = ["matrix", "table", "statement"].includes(v.type);
		const h = tall ? null : Math.max(320, Math.min(520, Math.floor(this.$root.find(".pbi-body").height() * 0.55)));
		$c.html(this.visual_html(v, idx, w, h));
		if (!tall) {
			const t = this.to_rows(v);
			$f.find(".pbi-focus-data").html(
				`<div class="pbi-focus-data-title">${__("Data")}</div>${this.simple_table(t.head, t.rows)}`
			);
		}
	}

	close_focus() {
		this.focus_idx = null;
		this.$root.find(".pbi-focus").remove();
	}

	/** Flatten a visual's data into a header and rows of display strings / numbers. */
	to_rows(v, raw = false) {
		const d = v.data;
		const f = (x, fmt) => (raw ? x : this.fmt(x, fmt || v.fmt));
		switch (v.type) {
			case "column":
			case "line":
				return {
					head: [__("Label")].concat(d.series.map((s) => s.name)),
					rows: d.labels.map((l, i) => [l].concat(d.series.map((s) => f(s.values[i])))),
				};
			case "combo":
				return {
					head: [__("Label"), d.columns.name, d.line.name],
					rows: d.labels.map((l, i) => [l, f(d.columns.values[i]), f(d.line.values[i], d.line.fmt)]),
				};
			case "pareto":
				return {
					head: [__("Item"), __("Revenue"), __("Cumulative %")],
					rows: d.labels.map((l, i) => [l, f(d.values[i]), f(d.cumulative[i], "pct")]),
				};
			case "gauge":
				return {
					head: [__("Measure"), __("Value")],
					rows: [
						[__("Achieved"), f(d.value)],
						[__("Target"), f(d.target)],
					],
				};
			case "heatmap":
				return { head: [""].concat(d.cols), rows: d.rows.map((r, i) => [r].concat(d.values[i].map((x) => f(x)))) };
			case "scatter":
				return {
					head: [__("Item"), d.x_label, d.y_label, __("Revenue")],
					rows: d.points.map((p) => [p.label, f(p.x, "num"), f(p.y, "pct"), f(p.r, "money")]),
				};
			case "matrix":
			case "table":
				return {
					head: d.columns.map((c) => c.label),
					rows: d.rows.map((r) => d.columns.map((c) => (c.fmt ? f(r[c.key], c.fmt) : r[c.key] ?? ""))),
				};
			case "statement":
				return {
					head: [__("Line"), __("This period"), __("Previous period"), __("Change %")],
					rows: d.rows.map((r) => [r.label, f(r.current, "money"), f(r.previous, "money"), f(r.change, "pct")]),
				};
			default:
				return { head: [__("Label"), __("Value")], rows: (d || []).map((r) => [r.label, f(r.value)]) };
		}
	}

	export_csv(visuals) {
		const csv_cell = (x) => {
			const s = x == null ? "" : String(x);
			return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
		};
		const parts = [];
		visuals.forEach((v) => {
			const t = this.to_rows(v, true);
			parts.push(csv_cell(v.title));
			parts.push(t.head.map(csv_cell).join(","));
			t.rows.forEach((r) => parts.push(r.map(csv_cell).join(",")));
			parts.push("");
		});
		const name = visuals.length === 1 ? visuals[0].title : PBI_PAGES.find((p) => p.key === this.page_key).label;
		const blob = new Blob([parts.join("\n")], { type: "text/csv;charset=utf-8" });
		const a = document.createElement("a");
		a.href = URL.createObjectURL(blob);
		a.download = `${name.replace(/[^\w\- ]+/g, "").trim() || "report"} - ${this.meta.from_date}.csv`;
		a.click();
		setTimeout(() => URL.revokeObjectURL(a.href), 1000);
	}

	// ---- formatting --------------------------------------------------------
	esc(s) {
		return frappe.utils.escape_html(s == null ? "" : String(s));
	}

	d(s) {
		return s ? frappe.datetime.str_to_user(s) : "";
	}

	range_text(f, t) {
		if (!f) return "";
		return f === t ? this.d(f) : `${this.d(f)} – ${this.d(t)}`;
	}

	period_label() {
		const m = this.meta || {};
		if (this.period === "custom") return this.range_text(m.from_date, m.to_date);
		return (PBI_PERIODS.find((p) => p.value === this.period) || {}).label || "";
	}

	num(v, digits = 0) {
		return Number(v || 0).toLocaleString("en-IN", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
	}

	/** Compact Indian units: 950 · 45.2K · 18.6L · 1.25Cr */
	compact(v) {
		const a = Math.abs(v);
		const sign = v < 0 ? "−" : "";
		const trim = (x, dp) => String(+x.toFixed(dp));
		if (a >= 1e7) return `${sign}${trim(a / 1e7, 2)}Cr`;
		if (a >= 1e5) return `${sign}${trim(a / 1e5, 1)}L`;
		if (a >= 1e3) return `${sign}${trim(a / 1e3, 1)}K`;
		return `${sign}${trim(a, a < 10 ? 1 : 0)}`;
	}

	/** Format a value. short = compact form for axes and labels. */
	fmt(v, fmt = "money", short = false) {
		if (v == null || v === "" || (typeof v === "number" && isNaN(v))) return "—";
		if (fmt === "date") return this.d(v);
		if (typeof v !== "number") v = Number(v);
		if (fmt === "pct") return `${this.num(v, 1)}%`;
		if (fmt === "num1") return this.num(v, 1);
		if (fmt === "num") return short ? this.compact(v) : this.num(v, Math.abs(v) < 10 && v % 1 ? 1 : 0);
		// money
		if (short) return `${v < 0 ? "−" : ""}${this.symbol}${this.compact(Math.abs(v))}`;
		const a = Math.abs(v);
		let s;
		if (a >= 1e7) s = `${(a / 1e7).toFixed(2)} Cr`;
		else if (a >= 1e5) s = `${(a / 1e5).toFixed(2)} L`;
		else s = this.num(a);
		return `${v < 0 ? "−" : ""}${this.symbol} ${s}`;
	}

	/** Text for tooltips: money is masked while values are hidden. */
	tipv(v, fmt) {
		if (this.hidden && (fmt || "money") === "money") return "•••";
		return this.fmt(v, fmt);
	}

	tip(title, rows) {
		return this.esc(
			`<div class="pbi-tip-title">${this.esc(title)}</div>` +
				rows
					.map(
						([color, label, value]) =>
							`<div class="pbi-tip-row">${
								color ? `<i style="background:${color}"></i>` : ""
							}<span>${this.esc(label)}</span><b>${this.esc(value)}</b></div>`
					)
					.join("")
		);
	}

	mcls(fmt) {
		return (fmt || "money") === "money" ? "pbi-m" : "";
	}

	// ---- KPI cards ---------------------------------------------------------
	kpi_card(k, i) {
		let change = "";
		if (k.change != null) {
			const up = k.change >= 0;
			const good = k.good === "up" ? up : k.good === "down" ? !up : null;
			const cls = good == null ? "pbi-neutral" : good ? "pbi-up" : "pbi-down";
			const p = PBI_PERIODS.find((x) => x.value === this.period) || {};
			change = `<div class="pbi-kpi-change ${cls}" title="${this.esc(
				`${__("Previous")}: ${this.fmt(k.prev, k.fmt)} (${this.range_text(this.meta.prev_from, this.meta.prev_to)})`
			)}">${up ? "▲" : "▼"} ${this.num(Math.abs(k.change), 1)}% <span>${p.compare || ""}</span></div>`;
		} else if (k.prev != null && k.fmt !== "pct") {
			change = `<div class="pbi-kpi-change pbi-neutral">${__("no data in previous period")}</div>`;
		}
		return `<div class="pbi-kpi" data-ki="${i}">
			<div class="pbi-kpi-label">${this.esc(k.label)}</div>
			<div class="pbi-kpi-value ${this.mcls(k.fmt)}">${this.fmt(k.value, k.fmt)}</div>
			${change}
			${k.sub ? `<div class="pbi-kpi-sub">${this.esc(k.sub)}</div>` : ""}
			<div class="pbi-spark"></div>
		</div>`;
	}

	draw_spark(i, el) {
		const k = this.data.kpis[i];
		const $s = $(el).find(".pbi-spark");
		if (!k.spark || k.spark.length < 2 || !k.spark.some((x) => x)) return $s.empty();
		const w = Math.floor($s.width());
		const h = 34;
		const vals = k.spark;
		const max = Math.max(...vals);
		const min = Math.min(0, ...vals);
		const x = (j) => (j / (vals.length - 1)) * (w - 4) + 2;
		const y = (v) => h - 3 - ((v - min) / (max - min || 1)) * (h - 8);
		const pts = vals.map((v, j) => `${x(j).toFixed(1)},${y(v).toFixed(1)}`);
		const color = PBI_COLORS[0];
		$s.html(`<svg width="${w}" height="${h}">
			<path d="M${pts[0]} L${pts.join(" L")} L${x(vals.length - 1)},${h} L${x(0)},${h}Z" fill="${color}" opacity="0.12"/>
			<polyline points="${pts.join(" ")}" fill="none" stroke="${color}" stroke-width="1.6"/>
			<circle cx="${x(vals.length - 1)}" cy="${y(vals[vals.length - 1])}" r="2.6" fill="${color}"/>
		</svg>`);
	}

	// ---- chart helpers -----------------------------------------------------
	nice_step(x) {
		const e = Math.floor(Math.log10(x));
		const f = x / 10 ** e;
		const n = f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10;
		return n * 10 ** e;
	}

	scale(min, max, count) {
		if (max === min) max = min + (min === 0 ? 1 : Math.abs(min));
		const step = this.nice_step((max - min) / count);
		const lo = Math.floor(min / step) * step;
		const hi = Math.ceil(max / step) * step;
		const ticks = [];
		for (let v = lo; v <= hi + step / 2; v += step) ticks.push(+v.toPrecision(12));
		return { min: lo, max: hi, ticks };
	}

	legend(idx, items) {
		const off = this.legend_off[idx] || new Set();
		return `<div class="pbi-legend">${items
			.map(
				(it, s) =>
					`<span class="pbi-legend-item ${off.has(s) ? "off" : ""}" data-s="${s}" title="${__(
						"Click to show / hide"
					)}"><i style="background:${it.color}"></i>${this.esc(it.name)}</span>`
			)
			.join("")}</div>`;
	}

	/** Cartesian frame with band x-axis. Returns geometry + axis svg. */
	frame(w, h, o) {
		const head = o.headroom ? 1.12 : 1;
		const t = this.scale(Math.min(0, o.min) * head, Math.max(o.max, 0) * head, Math.max(2, Math.min(6, Math.floor((h - 40) / 42))));
		const tl = t.ticks.map((v) => this.fmt(v, o.fmt, true));
		const ml = Math.max(26, Math.max(...tl.map((s) => s.length)) * PBI_CHAR + 10);
		let mr = 10;
		let rt = null;
		if (o.right) {
			const n = t.ticks.length - 1;
			const step = o.right.fixed ? o.right.max / n : this.nice_step(Math.max(o.right.max, 1e-9) / n);
			rt = { max: step * n, ticks: t.ticks.map((_x, i) => step * i) };
			mr = Math.max(26, Math.max(...rt.ticks.map((v) => this.fmt(v, o.right.fmt, true).length)) * PBI_CHAR + 10);
		}
		const mt = 8;
		const pw0 = Math.max(10, w - ml - mr);
		const band0 = pw0 / Math.max(o.labels.length, 1);
		// Few categories with long names: wrap onto two lines instead of skipping labels.
		const wrap =
			o.labels.length <= 8 && o.labels.some((l) => String(l).length * PBI_CHAR > band0 - 4) ? this.wrap_labels(o.labels, band0) : null;
		const mb = wrap ? 34 : 22;
		const pw = pw0;
		const ph = Math.max(10, h - mt - mb);
		const n = Math.max(o.labels.length, 1);
		const band = pw / n;
		const y = (v) => mt + ph - ((v - t.min) / (t.max - t.min)) * ph;
		const yr = rt ? (v) => mt + ph - (v / rt.max) * ph : null;
		let svg = "";
		t.ticks.forEach((v, i) => {
			const yy = y(v).toFixed(1);
			svg += `<line x1="${ml}" x2="${ml + pw}" y1="${yy}" y2="${yy}" class="pbi-grid-line ${
				v === 0 ? "pbi-zero" : ""
			}"/>`;
			svg += `<text x="${ml - 6}" y="${yy}" dy="3.5" text-anchor="end" class="pbi-axis ${this.mcls(o.fmt)}">${tl[i]}</text>`;
			if (rt) {
				svg += `<text x="${ml + pw + 6}" y="${yy}" dy="3.5" class="pbi-axis ${this.mcls(o.right.fmt)}">${this.fmt(
					rt.ticks[i],
					o.right.fmt,
					true
				)}</text>`;
			}
		});
		const maxlen = Math.max(...o.labels.map((l) => String(l).length), 1);
		const fit = Math.max(1, Math.floor(pw / (maxlen * PBI_CHAR + 8)));
		const step = wrap ? 1 : Math.ceil(n / fit);
		o.labels.forEach((l, i) => {
			if (wrap) {
				const x = (ml + band * (i + 0.5)).toFixed(1);
				svg += `<text x="${x}" y="${mt + ph + 15}" text-anchor="middle" class="pbi-axis">${wrap[i]
					.map((line, k) => `<tspan x="${x}" dy="${k ? 12 : 0}">${this.esc(line)}</tspan>`)
					.join("")}</text>`;
				return;
			}
			if (i % step) return;
			let text = String(l);
			const max_chars = Math.floor((band * step) / PBI_CHAR) - 1;
			if (text.length > max_chars && max_chars > 3) text = `${text.slice(0, max_chars - 1)}…`;
			svg += `<text x="${(ml + band * (i + 0.5)).toFixed(1)}" y="${mt + ph + 15}" text-anchor="middle" class="pbi-axis">${this.esc(
				text
			)}</text>`;
		});
		return { ml, mt, pw, ph, band, y, yr, svg, xc: (i) => ml + band * (i + 0.5) };
	}

	/** Split labels into at most two lines that fit the band width. */
	wrap_labels(labels, band) {
		const max = Math.max(Math.floor((band - 4) / PBI_CHAR), 4);
		return labels.map((l) => {
			const words = String(l).split(/\s+/);
			const lines = [""];
			words.forEach((word) => {
				const cur = lines[lines.length - 1];
				if (!cur) lines[lines.length - 1] = word;
				else if ((cur + " " + word).length <= max) lines[lines.length - 1] = `${cur} ${word}`;
				else lines.push(word);
			});
			const out = lines.slice(0, 2);
			if (lines.length > 2) out[1] = `${out[1]}…`;
			return out.map((x) => this.trunc(x, band - 2));
		});
	}

	/** Invisible hover bands with a tooltip for each x category. */
	hover_bands(g, labels, rows_for) {
		return labels
			.map(
				(l, i) =>
					`<rect class="pbi-hover" x="${(g.ml + g.band * i).toFixed(1)}" y="${g.mt}" width="${g.band.toFixed(
						1
					)}" height="${g.ph}" data-tip="${this.tip(l, rows_for(i))}"/>`
			)
			.join("");
	}

	svg(w, h, inner) {
		return `<svg class="pbi-svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">${inner}</svg>`;
	}

	color(i) {
		return PBI_COLORS[i % PBI_COLORS.length];
	}

	trunc(s, max_px) {
		s = String(s == null ? "" : s);
		const n = Math.floor(max_px / PBI_CHAR);
		return s.length > n ? `${s.slice(0, Math.max(n - 1, 1))}…` : s;
	}

	// ---- visuals -----------------------------------------------------------
	v_column(v, idx, w, h) {
		const d = v.data;
		const off = this.legend_off[idx] || new Set();
		const all = d.series.map((s, i) => ({ ...s, color: s.color || this.color(i), i }));
		const series = all.filter((s) => !off.has(s.i));
		const legend = all.length > 1 ? this.legend(idx, all) : "";
		const ch = h - (legend ? 24 : 0);
		const n = d.labels.length;
		let max = 0;
		let min = 0;
		for (let i = 0; i < n; i++) {
			if (d.stacked) {
				max = Math.max(max, series.reduce((a, s) => a + Math.max(s.values[i] || 0, 0), 0));
				min = Math.min(min, series.reduce((a, s) => a + Math.min(s.values[i] || 0, 0), 0));
			} else {
				series.forEach((s) => {
					max = Math.max(max, s.values[i] || 0);
					min = Math.min(min, s.values[i] || 0);
				});
			}
		}
		const g = this.frame(w, ch, { labels: d.labels, min, max, fmt: v.fmt, headroom: series.length === 1 && n <= 12 });
		const inner = Math.min(g.band * (n > 20 ? 0.76 : 0.6), 56 * Math.max(d.stacked ? 1 : series.length, 1));
		const pad = (g.band - inner) / 2;
		const bw = d.stacked || !series.length ? inner : inner / series.length;
		let bars = "";
		for (let i = 0; i < n; i++) {
			let pos = 0;
			let neg = 0;
			series.forEach((s, j) => {
				const val = s.values[i] || 0;
				let y0;
				let y1;
				if (d.stacked) {
					const base = val >= 0 ? pos : neg;
					y0 = g.y(base);
					y1 = g.y(base + val);
					if (val >= 0) pos += val;
					else neg += val;
				} else {
					y0 = g.y(0);
					y1 = g.y(val);
				}
				const x = g.ml + g.band * i + pad + (d.stacked ? 0 : j * bw);
				const top = Math.min(y0, y1);
				const hh = Math.max(Math.abs(y1 - y0), val ? 1 : 0);
				bars += `<rect x="${x.toFixed(1)}" y="${top.toFixed(1)}" width="${Math.max(bw - (series.length > 1 && !d.stacked ? 1 : 0), 1).toFixed(
					1
				)}" height="${hh.toFixed(1)}" fill="${s.color}" class="pbi-mark"/>`;
				if (series.length === 1 && n <= 12 && bw > 26 && val) {
					bars += `<text x="${(x + bw / 2).toFixed(1)}" y="${(top - 4).toFixed(1)}" text-anchor="middle" class="pbi-dlabel ${this.mcls(
						v.fmt
					)}">${this.fmt(val, v.fmt, true)}</text>`;
				}
			});
		}
		const hover = this.hover_bands(g, d.labels, (i) => series.map((s) => [s.color, s.name, this.tipv(s.values[i], v.fmt)]));
		return legend + this.svg(w, ch, g.svg + bars + hover);
	}

	v_line(v, idx, w, h) {
		const d = v.data;
		const off = this.legend_off[idx] || new Set();
		const all = d.series.map((s, i) => ({ ...s, color: s.color || (s.dashed ? "#8A8886" : this.color(i)), i }));
		const series = all.filter((s) => !off.has(s.i));
		const legend = all.length > 1 ? this.legend(idx, all) : "";
		const ch = h - (legend ? 24 : 0);
		const vals = series.flatMap((s) => s.values);
		const g = this.frame(w, ch, {
			labels: d.labels,
			min: Math.min(0, ...vals),
			max: Math.max(0, ...vals),
			fmt: v.fmt,
		});
		const n = d.labels.length;
		let marks = "";
		series.forEach((s) => {
			const pts = s.values.map((val, i) => [g.xc(i), g.y(val || 0)]);
			const line = pts.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
			if (s.area && pts.length) {
				const gid = `pbi-g-${idx}-${s.i}`;
				marks += `<defs><linearGradient id="${gid}" x1="0" x2="0" y1="0" y2="1">
					<stop offset="0" stop-color="${s.color}" stop-opacity="0.28"/>
					<stop offset="1" stop-color="${s.color}" stop-opacity="0.02"/></linearGradient></defs>`;
				marks += `<path d="M${pts[0][0].toFixed(1)},${g.y(0).toFixed(1)} L${line.replace(/ /g, " L")} L${pts[
					pts.length - 1
				][0].toFixed(1)},${g.y(0).toFixed(1)}Z" fill="url(#${gid})"/>`;
			}
			marks += `<polyline points="${line}" fill="none" stroke="${s.color}" stroke-width="${s.dashed ? 1.6 : 2.2}" ${
				s.dashed ? 'stroke-dasharray="5 4"' : ""
			} stroke-linejoin="round"/>`;
			if (n <= 40 || n === 1) {
				pts.forEach((p) => {
					marks += `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="${n === 1 ? 4 : 2.6}" fill="${s.color}" class="pbi-dot"/>`;
				});
			}
		});
		const hover = this.hover_bands(g, d.labels, (i) => series.map((s) => [s.color, s.name, this.tipv(s.values[i], v.fmt)]));
		return legend + this.svg(w, ch, g.svg + marks + hover);
	}

	v_combo(v, idx, w, h) {
		const d = v.data;
		const cc = this.color(0);
		const lc = this.color(2);
		const legend = `<div class="pbi-legend"><span class="pbi-legend-item static"><i style="background:${cc}"></i>${this.esc(
			d.columns.name
		)}</span><span class="pbi-legend-item static"><i class="pbi-line-key" style="background:${lc}"></i>${this.esc(
			d.line.name
		)}</span></div>`;
		const ch = h - 24;
		const g = this.frame(w, ch, {
			labels: d.labels,
			min: Math.min(0, ...d.columns.values),
			max: Math.max(0, ...d.columns.values),
			fmt: v.fmt,
			right: { max: Math.max(...d.line.values, 1), fmt: d.line.fmt || "num" },
		});
		const pad = (g.band - Math.min(g.band * 0.64, 56)) / 2;
		let marks = "";
		d.columns.values.forEach((val, i) => {
			const y1 = g.y(val || 0);
			const y0 = g.y(0);
			marks += `<rect x="${(g.ml + g.band * i + pad).toFixed(1)}" y="${Math.min(y0, y1).toFixed(1)}" width="${Math.max(
				g.band - pad * 2,
				1
			).toFixed(1)}" height="${Math.abs(y0 - y1).toFixed(1)}" fill="${cc}" class="pbi-mark"/>`;
		});
		const pts = d.line.values.map((val, i) => `${g.xc(i).toFixed(1)},${g.yr(val || 0).toFixed(1)}`);
		marks += `<polyline points="${pts.join(" ")}" fill="none" stroke="${lc}" stroke-width="2.2" stroke-linejoin="round"/>`;
		if (d.labels.length <= 40) {
			d.line.values.forEach((val, i) => {
				marks += `<circle cx="${g.xc(i).toFixed(1)}" cy="${g.yr(val || 0).toFixed(1)}" r="3" fill="${lc}" stroke="var(--pbi-card)" stroke-width="1.2"/>`;
			});
		}
		const hover = this.hover_bands(g, d.labels, (i) => [
			[cc, d.columns.name, this.tipv(d.columns.values[i], v.fmt)],
			[lc, d.line.name, this.tipv(d.line.values[i], d.line.fmt || "num")],
		]);
		return legend + this.svg(w, ch, g.svg + marks + hover);
	}

	v_pareto(v, idx, w, h) {
		const d = v.data;
		const cc = this.color(0);
		const lc = this.color(2);
		const legend = `<div class="pbi-legend"><span class="pbi-legend-item static"><i style="background:${cc}"></i>${__(
			"Revenue"
		)}</span><span class="pbi-legend-item static"><i class="pbi-line-key" style="background:${lc}"></i>${__(
			"Cumulative % of all item sales"
		)}</span></div>`;
		const ch = h - 24;
		const g = this.frame(w, ch, {
			labels: d.labels,
			min: 0,
			max: Math.max(...d.values),
			fmt: v.fmt,
			right: { max: 100, fmt: "pct", fixed: true },
		});
		const pad = (g.band - Math.min(g.band * 0.7, 56)) / 2;
		let marks = "";
		d.values.forEach((val, i) => {
			const y1 = g.y(val);
			marks += `<rect x="${(g.ml + g.band * i + pad).toFixed(1)}" y="${y1.toFixed(1)}" width="${Math.max(
				g.band - pad * 2,
				1
			).toFixed(1)}" height="${(g.y(0) - y1).toFixed(1)}" fill="${cc}" class="pbi-mark"/>`;
		});
		const y80 = g.yr(80).toFixed(1);
		marks += `<line x1="${g.ml}" x2="${g.ml + g.pw}" y1="${y80}" y2="${y80}" class="pbi-ref"/>
			<text x="${g.ml + g.pw - 4}" y="${y80 - 4}" text-anchor="end" class="pbi-ref-text">80%</text>`;
		const pts = d.cumulative.map((c, i) => `${g.xc(i).toFixed(1)},${g.yr(c).toFixed(1)}`);
		marks += `<polyline points="${pts.join(" ")}" fill="none" stroke="${lc}" stroke-width="2.2"/>`;
		d.cumulative.forEach((c, i) => {
			marks += `<circle cx="${g.xc(i).toFixed(1)}" cy="${g.yr(c).toFixed(1)}" r="3" fill="${lc}"/>`;
		});
		const hover = this.hover_bands(g, d.labels, (i) => [
			[cc, __("Revenue"), this.tipv(d.values[i], v.fmt)],
			[lc, __("Cumulative"), this.fmt(d.cumulative[i], "pct")],
		]);
		return legend + this.svg(w, ch, g.svg + marks + hover);
	}

	v_bar(v, idx, w, h) {
		const rows = (v.data || []).filter((r) => Number(r.value) > 0);
		const n = rows.length;
		const max = Math.max(...rows.map((r) => r.value), 1);
		const label_w = Math.min(w * 0.38, Math.max(...rows.map((r) => String(r.label || "").length)) * PBI_CHAR + 10);
		const value_w = Math.max(...rows.map((r) => this.fmt(r.value, v.fmt, true).length)) * PBI_CHAR + 10;
		const bar_w = Math.max(w - label_w - value_w, 20);
		const row_h = Math.min(30, h / n);
		const bh = Math.max(row_h * 0.62, 4);
		const top = 0;
		const total = rows.reduce((a, r) => a + r.value, 0);
		let s = "";
		rows.forEach((r, i) => {
			const y = top + row_h * i;
			const bw = Math.max((r.value / max) * bar_w, 1);
			const other = r.label === __("Other");
			s += `<g data-tip="${this.tip(r.label, [
				[this.color(0), v.fmt === "num" ? __("Count") : __("Value"), this.tipv(r.value, v.fmt)],
				["", __("Share"), this.fmt((r.value / total) * 100, "pct")],
			])}" class="pbi-row">
				<rect x="0" y="${y}" width="${w}" height="${row_h}" class="pbi-row-bg"/>
				<text x="${label_w - 8}" y="${y + row_h / 2}" dy="3.5" text-anchor="end" class="pbi-axis pbi-cat">${this.esc(
					this.trunc(r.label, label_w - 10)
				)}</text>
				<rect x="${label_w}" y="${(y + (row_h - bh) / 2).toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(
					1
				)}" fill="${other ? "#A19F9D" : this.color(0)}" class="pbi-mark"/>
				<text x="${(label_w + bw + 5).toFixed(1)}" y="${y + row_h / 2}" dy="3.5" class="pbi-dlabel ${this.mcls(
					v.fmt
				)}">${this.fmt(r.value, v.fmt, true)}</text>
			</g>`;
		});
		return this.svg(w, Math.min(h, row_h * n + 2), s);
	}

	arc(cx, cy, r0, r1, a0, a1) {
		const p = (r, a) => [cx + r * Math.cos(a), cy + r * Math.sin(a)];
		const large = a1 - a0 > Math.PI ? 1 : 0;
		const [x0, y0] = p(r1, a0);
		const [x1, y1] = p(r1, a1);
		const [x2, y2] = p(r0, a1);
		const [x3, y3] = p(r0, a0);
		return `M${x0.toFixed(2)},${y0.toFixed(2)} A${r1},${r1} 0 ${large} 1 ${x1.toFixed(2)},${y1.toFixed(2)} L${x2.toFixed(
			2
		)},${y2.toFixed(2)} A${r0},${r0} 0 ${large} 0 ${x3.toFixed(2)},${y3.toFixed(2)}Z`;
	}

	v_donut(v, idx, w, h) {
		const rows = (v.data || []).filter((r) => Number(r.value) > 0);
		const total = rows.reduce((a, r) => a + r.value, 0);
		const side = w >= 340;
		const size = side ? Math.min(h, w * 0.5) : Math.min(w, h - rows.length * 20 - 8);
		const r1 = Math.max(size / 2 - 6, 30);
		const r0 = r1 * 0.62;
		const cx = side ? r1 + 6 : w / 2;
		const cy = r1 + 6;
		let a = -Math.PI / 2;
		let paths = "";
		rows.forEach((r, i) => {
			const frac = r.value / total;
			let a1 = a + frac * Math.PI * 2;
			if (frac >= 0.9999) a1 = a + Math.PI * 2 - 0.0001;
			const color = r.label === __("Other") ? "#A19F9D" : this.color(i);
			paths += `<path d="${this.arc(cx, cy, r0, r1, a, a1)}" fill="${color}" class="pbi-mark pbi-slice" data-tip="${this.tip(
				r.label,
				[
					[color, __("Value"), this.tipv(r.value, v.fmt)],
					["", __("Share"), this.fmt(frac * 100, "pct")],
				]
			)}"/>`;
			a = a1;
		});
		const center = `<text x="${cx}" y="${cy - 4}" text-anchor="middle" class="pbi-donut-total ${this.mcls(v.fmt)}">${this.fmt(
			total,
			v.fmt,
			true
		)}</text><text x="${cx}" y="${cy + 13}" text-anchor="middle" class="pbi-axis">${__("Total")}</text>`;
		const legend = rows
			.map((r, i) => {
				const color = r.label === __("Other") ? "#A19F9D" : this.color(i);
				return `<div class="pbi-dlegend-row"><i style="background:${color}"></i><span class="pbi-dlegend-label">${this.esc(
					r.label
				)}</span><b>${this.fmt((r.value / total) * 100, "pct")}</b></div>`;
			})
			.join("");
		return `<div class="pbi-donut ${side ? "side" : ""}">
			${this.svg(side ? r1 * 2 + 12 : w, r1 * 2 + 12, paths + center)}
			<div class="pbi-dlegend">${legend}</div></div>`;
	}

	squarify(values, x, y, w, h) {
		const total = values.reduce((a, b) => a + b, 0) || 1;
		const items = values.map((v, i) => ({ a: (v / total) * w * h, i }));
		const out = [];
		let row = [];
		const worst = (r, side) => {
			const s = r.reduce((a, b) => a + b.a, 0);
			const mx = Math.max(...r.map((b) => b.a));
			const mn = Math.min(...r.map((b) => b.a));
			return Math.max((side * side * mx) / (s * s), (s * s) / (side * side * mn));
		};
		const layout = (r) => {
			const s = r.reduce((a, b) => a + b.a, 0);
			if (w >= h) {
				const cw = s / h;
				let yy = y;
				r.forEach((b) => {
					const bh = b.a / cw;
					out.push({ i: b.i, x, y: yy, w: cw, h: bh });
					yy += bh;
				});
				x += cw;
				w -= cw;
			} else {
				const rh = s / w;
				let xx = x;
				r.forEach((b) => {
					const bw = b.a / rh;
					out.push({ i: b.i, x: xx, y, w: bw, h: rh });
					xx += bw;
				});
				y += rh;
				h -= rh;
			}
		};
		while (items.length) {
			const side = Math.min(w, h);
			const it = items[0];
			if (!row.length || worst(row.concat(it), side) <= worst(row, side)) {
				row.push(it);
				items.shift();
			} else {
				layout(row);
				row = [];
			}
		}
		if (row.length) layout(row);
		return out;
	}

	v_treemap(v, idx, w, h) {
		const rows = (v.data || []).filter((r) => Number(r.value) > 0).sort((a, b) => b.value - a.value);
		const total = rows.reduce((a, r) => a + r.value, 0);
		const cells = this.squarify(
			rows.map((r) => r.value),
			0,
			0,
			w,
			h
		);
		let s = "";
		cells.forEach((c) => {
			const r = rows[c.i];
			const color = r.label === __("Other") ? "#A19F9D" : this.color(c.i);
			const big = c.w > 60 && c.h > 34;
			s += `<g data-tip="${this.tip(r.label, [
				[color, __("Value"), this.tipv(r.value, v.fmt)],
				["", __("Share"), this.fmt((r.value / total) * 100, "pct")],
			])}"><rect x="${c.x.toFixed(1)}" y="${c.y.toFixed(1)}" width="${Math.max(c.w - 2, 0).toFixed(1)}" height="${Math.max(
				c.h - 2,
				0
			).toFixed(1)}" fill="${color}" class="pbi-mark"/>`;
			if (big) {
				s += `<text x="${(c.x + 6).toFixed(1)}" y="${(c.y + 16).toFixed(1)}" class="pbi-tm-label">${this.esc(
					this.trunc(r.label, c.w - 12)
				)}</text>
				<text x="${(c.x + 6).toFixed(1)}" y="${(c.y + 30).toFixed(1)}" class="pbi-tm-value ${this.mcls(v.fmt)}">${this.fmt(
					r.value,
					v.fmt,
					true
				)}</text>`;
			}
			s += "</g>";
		});
		return this.svg(w, h, s);
	}

	v_gauge(v, idx, w, h) {
		const d = v.data;
		const value = Number(d.value) || 0;
		const target = Number(d.target) || 0;
		const max = target ? Math.max(target * 1.25, value) : Math.max(value * 2, 1);
		const r1 = Math.max(Math.min(w / 2 - 24, h * 0.62), 40);
		const r0 = r1 * 0.74;
		const cx = w / 2;
		const cy = Math.min(h * 0.68, r1 + 18);
		const ang = (x) => Math.PI + (Math.min(x, max) / max) * Math.PI;
		let s = `<path d="${this.arc(cx, cy, r0, r1, Math.PI, 2 * Math.PI - 0.0001)}" class="pbi-gauge-track"/>`;
		if (value > 0) {
			s += `<path d="${this.arc(cx, cy, r0, r1, Math.PI, ang(value))}" fill="${
				target && value >= target ? PBI_GOOD : this.color(0)
			}" class="pbi-mark" data-tip="${this.tip(d.label || "", [
				[this.color(0), __("Achieved"), this.tipv(value)],
				["", __("Target"), target ? this.tipv(target) : __("Not set")],
			])}"/>`;
		}
		if (target) {
			const a = ang(target);
			const p = (r) => `${(cx + r * Math.cos(a)).toFixed(1)},${(cy + r * Math.sin(a)).toFixed(1)}`;
			s += `<polyline points="${p(r0 - 6)} ${p(r1 + 6)}" class="pbi-gauge-target"/>`;
		}
		s += `<text x="${cx}" y="${cy - r0 * 0.3}" text-anchor="middle" class="pbi-gauge-value pbi-m">${this.fmt(value, "money", true)}</text>`;
		s += `<text x="${cx}" y="${cy - r0 * 0.3 + 18}" text-anchor="middle" class="pbi-axis">${
			target ? __("{0}% of target", [this.num((value / target) * 100, 1)]) : __("No target set")
		}</text>`;
		s += `<text x="${cx - (r0 + r1) / 2}" y="${cy + 16}" text-anchor="middle" class="pbi-axis">0</text>`;
		s += `<text x="${cx + (r0 + r1) / 2}" y="${cy + 16}" text-anchor="middle" class="pbi-axis pbi-m">${this.fmt(max, "money", true)}</text>`;
		const foot = target
			? `${__("Target")}: <b class="pbi-m">${this.fmt(target)}</b> · ${__("Still needed")}: <b class="pbi-m">${this.fmt(
					Math.max(target - value, 0)
			  )}</b>`
			: __("Set a monthly sales target in Business Dashboard Setting");
		return this.svg(w, Math.min(h - 26, cy + 24), s) + `<div class="pbi-gauge-foot">${foot}</div>`;
	}

	v_waterfall(v, idx, w, h) {
		const steps = v.data;
		let run = 0;
		const bars = steps.map((st) => {
			let from;
			let to;
			if (st.kind === "total") {
				from = 0;
				to = st.value;
				run = st.value;
			} else {
				from = run;
				to = run + st.value;
				run = to;
			}
			return { ...st, from, to };
		});
		const vals = bars.flatMap((b) => [b.from, b.to]);
		const g = this.frame(w, h, {
			labels: steps.map((s) => s.label),
			min: Math.min(0, ...vals),
			max: Math.max(0, ...vals),
			fmt: v.fmt,
			headroom: true,
		});
		const pad = (g.band - Math.min(g.band * 0.64, 72)) / 2;
		let s = "";
		bars.forEach((b, i) => {
			const color = b.kind === "total" ? (b.value < 0 ? PBI_BAD : this.color(1)) : b.value >= 0 ? PBI_GOOD : PBI_BAD;
			const y0 = g.y(b.from);
			const y1 = g.y(b.to);
			const x = g.ml + g.band * i + pad;
			const bw = g.band - pad * 2;
			s += `<rect x="${x.toFixed(1)}" y="${Math.min(y0, y1).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(
				Math.abs(y1 - y0),
				1
			).toFixed(1)}" fill="${color}" class="pbi-mark" data-tip="${this.tip(b.label, [[color, __("Amount"), this.tipv(b.value, v.fmt)]])}"/>`;
			s += `<text x="${(x + bw / 2).toFixed(1)}" y="${(Math.min(y0, y1) - 4).toFixed(1)}" text-anchor="middle" class="pbi-dlabel ${this.mcls(
				v.fmt
			)}">${this.fmt(b.value, v.fmt, true)}</text>`;
			if (i < bars.length - 1) {
				const yy = g.y(b.to).toFixed(1);
				s += `<line x1="${(x + bw).toFixed(1)}" x2="${(x + g.band).toFixed(1)}" y1="${yy}" y2="${yy}" class="pbi-connector"/>`;
			}
		});
		return this.svg(w, h, g.svg + s);
	}

	v_funnel(v, idx, w, h) {
		const rows = v.data || [];
		const max = Math.max(...rows.map((r) => r.value), 1);
		const first = rows[0] ? rows[0].value : 0;
		const label_w = Math.min(w * 0.36, Math.max(...rows.map((r) => String(r.label).length)) * PBI_CHAR + 12);
		const pct_w = 52;
		const area = w - label_w - pct_w;
		const row_h = Math.min(44, h / rows.length);
		let s = "";
		rows.forEach((r, i) => {
			const bw = Math.max((r.value / max) * area, 2);
			const x = label_w + (area - bw) / 2;
			const y = row_h * i + row_h * 0.12;
			const bh = row_h * 0.76;
			const pct = first ? (r.value / first) * 100 : 0;
			s += `<g data-tip="${this.tip(r.label, [
				[this.color(i), __("Value"), this.tipv(r.value, v.fmt)],
				["", __("% of first"), this.fmt(pct, "pct")],
				i ? ["", __("% of previous"), rows[i - 1].value ? this.fmt((r.value / rows[i - 1].value) * 100, "pct") : "—"] : null,
			].filter(Boolean))}">
				<text x="${label_w - 8}" y="${y + bh / 2}" dy="3.5" text-anchor="end" class="pbi-axis pbi-cat">${this.esc(
					this.trunc(r.label, label_w - 10)
				)}</text>
				<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" fill="${this.color(
					i
				)}" class="pbi-mark" rx="2"/>
				<text x="${bw < 50 ? (x + bw + 6).toFixed(1) : label_w + area / 2}" y="${y + bh / 2}" dy="4" text-anchor="${
					bw < 50 ? "start" : "middle"
				}" class="pbi-funnel-value ${bw < 50 ? "outside" : ""} ${this.mcls(v.fmt)}">${this.fmt(r.value, v.fmt, true)}</text>
				<text x="${w - 4}" y="${y + bh / 2}" dy="3.5" text-anchor="end" class="pbi-axis">${this.num(pct, 0)}%</text>
			</g>`;
		});
		return this.svg(w, row_h * rows.length, s);
	}

	v_heatmap(v, idx, w, h) {
		const d = v.data;
		const max = Math.max(...d.values.flat(), 1);
		const ml = 34;
		const mt = 4;
		const mb = 18;
		const cw = (w - ml) / d.cols.length;
		const chh = (h - mt - mb - 18) / d.rows.length;
		let s = "";
		d.rows.forEach((row, ri) => {
			s += `<text x="${ml - 6}" y="${mt + chh * (ri + 0.5)}" dy="3.5" text-anchor="end" class="pbi-axis">${this.esc(row)}</text>`;
			d.values[ri].forEach((val, ci) => {
				const t = val / max;
				const fill = val ? this.heat_color(t) : "var(--pbi-track)";
				s += `<rect x="${(ml + cw * ci + 1).toFixed(1)}" y="${(mt + chh * ri + 1).toFixed(1)}" width="${Math.max(cw - 2, 1).toFixed(
					1
				)}" height="${Math.max(chh - 2, 1).toFixed(1)}" fill="${fill}" rx="2" class="pbi-mark" data-tip="${this.tip(
					`${row} · ${d.cols[ci]}:00`,
					[[fill, __("Sales"), this.tipv(val, v.fmt)]]
				)}"/>`;
				if (cw > 46 && chh > 18 && val) {
					s += `<text x="${(ml + cw * (ci + 0.5)).toFixed(1)}" y="${(mt + chh * (ri + 0.5)).toFixed(1)}" dy="3.5" text-anchor="middle" class="pbi-heat-label ${
						t > 0.5 ? "light" : ""
					} ${this.mcls(v.fmt)}">${this.fmt(val, v.fmt, true)}</text>`;
				}
			});
		});
		const step = Math.ceil(d.cols.length / Math.max(1, Math.floor((w - ml) / 26)));
		d.cols.forEach((c, ci) => {
			if (ci % step) return;
			s += `<text x="${(ml + cw * (ci + 0.5)).toFixed(1)}" y="${mt + chh * d.rows.length + 13}" text-anchor="middle" class="pbi-axis">${c}</text>`;
		});
		const ly = mt + chh * d.rows.length + 22;
		const lw = Math.min(160, w - ml - 80);
		s += `<defs><linearGradient id="pbi-heat-${idx}"><stop offset="0" stop-color="${this.heat_color(0.02)}"/><stop offset="0.5" stop-color="${this.heat_color(
			0.5
		)}"/><stop offset="1" stop-color="${this.heat_color(1)}"/></linearGradient></defs>
			<text x="${ml}" y="${ly + 9}" class="pbi-axis">${__("Low")}</text>
			<rect x="${ml + 28}" y="${ly + 2}" width="${lw}" height="8" rx="2" fill="url(#pbi-heat-${idx})"/>
			<text x="${ml + 34 + lw}" y="${ly + 9}" class="pbi-axis">${__("High")}</text>`;
		return this.svg(w, h, s);
	}

	heat_color(t) {
		// light blue → Power BI blue → navy
		const stops = [
			[222, 239, 255],
			[17, 141, 255],
			[18, 35, 158],
		];
		const seg = t < 0.5 ? 0 : 1;
		const k = t < 0.5 ? t / 0.5 : (t - 0.5) / 0.5;
		const c = stops[seg].map((a, i) => Math.round(a + (stops[seg + 1][i] - a) * k));
		return `rgb(${c.join(",")})`;
	}

	v_scatter(v, idx, w, h) {
		const d = v.data;
		const pts = d.points;
		const groups = [...new Set(pts.map((p) => p.group || ""))].sort();
		const gcolor = (gname) => this.color([0, 2, 4, 5][groups.indexOf(gname) % 4]);
		const legend = groups.length > 1 ? `<div class="pbi-legend">${groups
			.map((gname) => `<span class="pbi-legend-item static"><i style="background:${gcolor(gname)}"></i>${__("Class")} ${this.esc(gname)}</span>`)
			.join("")}</div>` : "";
		const ch = h - (legend ? 24 : 0);
		const ys = this.scale(Math.min(0, ...pts.map((p) => p.y)), Math.max(0, ...pts.map((p) => p.y)), 5);
		const xs = this.scale(0, Math.max(...pts.map((p) => p.x), 1), 6);
		const ml = 46;
		const mb = 34;
		const mt = 10;
		const mr = 14;
		const pw = w - ml - mr;
		const ph = ch - mt - mb;
		const X = (x) => ml + ((x - xs.min) / (xs.max - xs.min)) * pw;
		const Y = (y) => mt + ph - ((y - ys.min) / (ys.max - ys.min)) * ph;
		const rmax = Math.max(...pts.map((p) => p.r), 1);
		let s = "";
		ys.ticks.forEach((t) => {
			s += `<line x1="${ml}" x2="${ml + pw}" y1="${Y(t).toFixed(1)}" y2="${Y(t).toFixed(1)}" class="pbi-grid-line ${t === 0 ? "pbi-zero" : ""}"/>
				<text x="${ml - 6}" y="${Y(t).toFixed(1)}" dy="3.5" text-anchor="end" class="pbi-axis">${this.num(t, 0)}%</text>`;
		});
		xs.ticks.forEach((t) => {
			s += `<text x="${X(t).toFixed(1)}" y="${mt + ph + 14}" text-anchor="middle" class="pbi-axis">${this.fmt(t, "num", true)}</text>`;
		});
		s += `<text x="${ml + pw / 2}" y="${ch - 3}" text-anchor="middle" class="pbi-axis-title">${this.esc(d.x_label)}</text>`;
		s += `<text transform="translate(11 ${mt + ph / 2}) rotate(-90)" text-anchor="middle" class="pbi-axis-title">${this.esc(d.y_label)}</text>`;
		[...pts]
			.sort((a, b) => b.r - a.r)
			.forEach((p) => {
				const r = 4 + Math.sqrt(p.r / rmax) * 16;
				const color = gcolor(p.group || "");
				s += `<circle cx="${X(p.x).toFixed(1)}" cy="${Y(p.y).toFixed(1)}" r="${r.toFixed(1)}" fill="${color}" fill-opacity="0.55" stroke="${color}" class="pbi-mark pbi-bubble" data-tip="${this.tip(
					p.label,
					[
						[color, d.x_label, this.fmt(p.x, "num")],
						["", d.y_label, this.fmt(p.y, "pct")],
						["", __("Revenue"), this.tipv(p.r, "money")],
						p.group ? ["", __("ABC class"), p.group] : null,
					].filter(Boolean)
				)}"/>`;
			});
		return legend + this.svg(w, ch, s);
	}

	cell(col, value, ctx) {
		if (col.key === "label") return `<td class="pbi-td-label" title="${this.esc(value)}">${this.esc(value)}</td>`;
		const txt = col.fmt ? this.fmt(value, col.fmt) : this.esc(value ?? "");
		const m = col.fmt === "money" ? "pbi-m" : "";
		if (value == null || value === "") return `<td class="pbi-num pbi-muted">—</td>`;
		switch (col.style) {
			case "bar": {
				const pct = ctx.max[col.key] ? Math.max((Math.abs(value) / ctx.max[col.key]) * 100, 0) : 0;
				const color = value < 0 ? PBI_BAD : this.color(0);
				return `<td class="pbi-num pbi-databar"><span class="pbi-bar-bg" style="width:${pct.toFixed(
					1
				)}%;background:${color}"></span><span class="${m}">${txt}</span></td>`;
			}
			case "scale": {
				const lo = ctx.min[col.key];
				const hi = ctx.max[col.key];
				const t = hi > lo ? (value - lo) / (hi - lo) : 1;
				const c = t < 0.5 ? `rgba(214,69,80,${0.35 - t * 0.5})` : `rgba(26,171,64,${(t - 0.5) * 0.6})`;
				return `<td class="pbi-num" style="background:${c}">${txt}</td>`;
			}
			case "alert": {
				const cls = value < 7 ? "red" : value < 15 ? "amber" : "";
				return `<td class="pbi-num">${cls ? `<span class="pbi-pill ${cls}">${txt}</span>` : txt}</td>`;
			}
			case "late": {
				const cls = value > 30 ? "red" : "amber";
				return `<td class="pbi-num"><span class="pbi-pill ${cls}">${txt}</span></td>`;
			}
			case "alert_money":
				return `<td class="pbi-num ${value > 0 ? "pbi-down" : "pbi-muted"}"><span class="${m}">${txt}</span></td>`;
			case "tag":
				return `<td><span class="pbi-tag pbi-tag-${this.esc(value)}">${this.esc(value)}</span></td>`;
			default:
				return `<td class="pbi-num"><span class="${m}">${txt}</span></td>`;
		}
	}

	v_matrix(v, idx, w, h) {
		const d = v.data;
		let rows = [...d.rows];
		const sort = this.sort[idx];
		if (sort) {
			rows.sort((a, b) => {
				const x = a[sort.key];
				const y = b[sort.key];
				if (x == null) return 1;
				if (y == null) return -1;
				const c = typeof x === "number" ? x - y : String(x).localeCompare(String(y));
				return sort.dir === "asc" ? c : -c;
			});
		}
		const ctx = { max: {}, min: {} };
		d.columns.forEach((c) => {
			const vals = rows.map((r) => r[c.key]).filter((x) => typeof x === "number");
			ctx.max[c.key] = c.style === "bar" ? Math.max(...vals.map(Math.abs), 0) : Math.max(...vals);
			ctx.min[c.key] = Math.min(...vals);
		});
		const head = d.columns
			.map((c) => {
				const arrow = sort && sort.key === c.key ? (sort.dir === "asc" ? " ▲" : " ▼") : "";
				return `<th data-key="${c.key}" class="${c.key === "label" ? "" : "pbi-num"}">${this.esc(c.label)}${arrow}</th>`;
			})
			.join("");
		const body = rows.map((r) => `<tr>${d.columns.map((c) => this.cell(c, r[c.key], ctx)).join("")}</tr>`).join("");
		let total = "";
		if (d.total && rows.length) {
			const sums = {};
			d.columns.forEach((c) => {
				if (c.fmt === "money" || (c.fmt === "num" && !["stock", "cover"].includes(c.key))) {
					sums[c.key] = rows.reduce((a, r) => a + (Number(r[c.key]) || 0), 0);
				}
			});
			if (sums.revenue && sums.profit != null) sums.margin = (sums.profit / sums.revenue) * 100;
			if (d.columns.some((c) => c.key === "share")) sums.share = rows.reduce((a, r) => a + (r.share || 0), 0);
			total = `<tr class="pbi-total">${d.columns
				.map((c) =>
					c.key === "label"
						? `<td>${__("Total")}</td>`
						: `<td class="pbi-num"><span class="${c.fmt === "money" ? "pbi-m" : ""}">${
								sums[c.key] != null ? this.fmt(sums[c.key], c.fmt) : ""
						  }</span></td>`
				)
				.join("")}</tr>`;
		}
		return `<div class="pbi-table-wrap" style="${h ? `max-height:${h}px` : ""}"><table class="pbi-table">
			<thead><tr>${head}</tr></thead><tbody>${body}${total}</tbody></table></div>`;
	}

	v_table(v, idx, w, h) {
		return this.v_matrix(v, idx, w, h);
	}

	v_statement(v) {
		const p = PBI_PERIODS.find((x) => x.value === this.period) || {};
		const rows = v.data.rows
			.map((r) => {
				let ch = `<span class="pbi-muted">—</span>`;
				if (r.change != null) {
					const up = r.change >= 0;
					const good = r.good === "down" ? !up : up;
					ch = `<span class="${good ? "pbi-up" : "pbi-down"}">${up ? "▲" : "▼"} ${this.num(Math.abs(r.change), 1)}%</span>`;
				}
				return `<tr class="${r.bold ? "pbi-bold" : ""}"><td class="pbi-td-label">${this.esc(r.label)}</td>
					<td class="pbi-num"><span class="pbi-m">${this.fmt(r.current)}</span></td>
					<td class="pbi-num"><span class="pbi-m">${this.fmt(r.previous)}</span></td>
					<td class="pbi-num">${ch}</td></tr>`;
			})
			.join("");
		return `<div class="pbi-table-wrap"><table class="pbi-table pbi-statement">
			<thead><tr><th>${__("Line")}</th><th class="pbi-num">${this.esc(this.period_label())}</th>
			<th class="pbi-num" title="${this.esc(this.range_text(this.meta.prev_from, this.meta.prev_to))}">${__(
				"Previous period"
			)}</th><th class="pbi-num">${__("Change")}</th></tr></thead>
			<tbody>${rows}</tbody></table></div>
			<div class="pbi-foot">${this.esc(p.compare || "")} · ${this.range_text(this.meta.prev_from, this.meta.prev_to)}</div>`;
	}

	simple_table(head, rows) {
		return `<div class="pbi-table-wrap"><table class="pbi-table">
			<thead><tr>${head.map((x, i) => `<th class="${i ? "pbi-num" : ""}">${this.esc(x)}</th>`).join("")}</tr></thead>
			<tbody>${rows
				.map(
					(r) =>
						`<tr>${r
							.map((x, i) => `<td class="${i ? "pbi-num" : "pbi-td-label"}"><span class="${i ? "pbi-m" : ""}">${this.esc(x)}</span></td>`)
							.join("")}</tr>`
				)
				.join("")}</tbody></table></div>`;
	}
}
