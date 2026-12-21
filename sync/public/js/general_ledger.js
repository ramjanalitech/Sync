// "WhatsApp Send" button on the General Ledger report (loaded app-wide via
// app_include_js). ERPNext defines frappe.query_reports["General Ledger"] when
// the report opens; we wrap its onload to add the button.
(() => {
	const REPORT = "General Ledger";
	const LABEL = __("WhatsApp Send");

	function add_button(report) {
		report.page.remove_inner_button(LABEL);
		report.page.add_inner_button(LABEL, () => send(report));
	}

	function send(report) {
		const filters = report.get_values();
		if (!filters) return;
		const party = filters.party || [];
		if (filters.party_type !== "Customer" || party.length !== 1) {
			frappe.msgprint(__("Set Party Type = Customer and select one Customer to send the ledger on WhatsApp."));
			return;
		}
		frappe.confirm(
			__("Send the ledger of {0} ({1} to {2}) on WhatsApp?", [
				party[0].bold(),
				frappe.datetime.str_to_user(filters.from_date),
				frappe.datetime.str_to_user(filters.to_date),
			]),
			() =>
				frappe.call({
					method: "sync.general_ledger.send_ledger_whatsapp",
					args: { filters },
					freeze: true,
					freeze_message: __("Sending ledger on WhatsApp..."),
					callback: (r) => {
						if (r.message && r.message.status === "Sent") {
							frappe.show_alert({ message: __("Ledger sent on WhatsApp to {0}", [r.message.mobile]), indicator: "green" });
						}
					},
				})
		);
	}

	function wrap(settings) {
		if (!settings || settings.__sync_whatsapp) return settings;
		const onload = settings.onload;
		settings.onload = function (report) {
			const out = onload ? onload.apply(this, arguments) : undefined;
			add_button(report);
			return out;
		};
		settings.__sync_whatsapp = true;
		return settings;
	}

	frappe.provide("frappe.query_reports");
	let settings = wrap(frappe.query_reports[REPORT]);
	Object.defineProperty(frappe.query_reports, REPORT, {
		configurable: true,
		enumerable: true,
		get: () => settings,
		set: (value) => {
			settings = wrap(value);
		},
	});
})();
