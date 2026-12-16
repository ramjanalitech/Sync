// Copyright (c) 2026, RamjanAli Lal and contributors
// For license information, please see license.txt

const CREG = "sync.sync.doctype.customer_registration.customer_registration.";
const CREG_APPROVERS = ["Accounts Manager", "System Manager"];

frappe.ui.form.on("Customer Registration", {
	setup(frm) {
		frm.set_query("customer_group", () => ({ filters: { is_group: 0 } }));
		frm.set_query("sales_zone", () => ({ filters: { is_group: 0 } }));
	},
	refresh(frm) {
		const status = frm.doc.status;
		const approver = CREG_APPROVERS.some((r) => frappe.user.has_role(r));
		frm.set_intro("");

		if (frm.is_new()) {
			frm.set_intro(__("Enter the company name, WhatsApp number and branch, save, then click Send Form on WhatsApp."), "blue");
			return;
		}

		if (["Draft", "Link Sent"].includes(status)) {
			frm.add_custom_button(
				status === "Draft" ? __("Send Form on WhatsApp") : __("Resend Link"),
				() => creg_call(frm, "send_link", {}, status === "Draft" ? __("Sending link…") : __("Resending link…")),
			).addClass(status === "Draft" ? "btn-primary" : "");
		}
		if (status === "Link Sent") {
			frm.set_intro(__("Waiting for the customer to fill the form. Link valid until {0}.", [frappe.datetime.str_to_user(frm.doc.link_expires_on)]), "blue");
		}
		if (status === "Sent Back") {
			frm.set_intro(__("Sent back to the customer for correction. Link valid until {0}.", [frappe.datetime.str_to_user(frm.doc.link_expires_on)]), "orange");
		}

		if (status === "Submitted") {
			frm.set_intro(
				approver
					? __("Customer has submitted. Check the details and documents, fill the Office Use tab, then Approve.")
					: __("Customer has submitted. Waiting for Accounts Manager to verify."),
				"orange",
			);
			if (approver) {
				frm.add_custom_button(__("Approve & Create Customer"), () => creg_approve(frm)).addClass("btn-primary");
				frm.add_custom_button(__("Send Back for Correction"), () =>
					creg_remarks(frm, __("Send Back for Correction"), __("What should the customer correct? (sent on WhatsApp)"), "send_back"),
				);
			}
		}
		if (approver && ["Draft", "Link Sent", "Submitted", "Sent Back"].includes(status)) {
			frm.add_custom_button(__("Reject"), () =>
				creg_remarks(frm, __("Reject Registration"), __("Reason for rejecting (internal)"), "reject"),
			);
		}

		if (status === "Approved" && frm.doc.customer) {
			frm.set_intro(__("Approved. Customer {0} was created.", [`<a href="/app/customer/${encodeURIComponent(frm.doc.customer)}">${frappe.utils.escape_html(frm.doc.customer)}</a>`]), "green");
			frm.add_custom_button(__("Open Customer"), () => frappe.set_route("Form", "Customer", frm.doc.customer));
		}
		if (status === "Rejected") {
			frm.set_intro(__("Rejected: {0}", [frappe.utils.escape_html(frm.doc.review_remarks || "")]), "red");
		}

		// Customer-filled data is read-only for staff once submitted (except office use fields).
		const locked = !["Draft", "Link Sent"].includes(status);
		const staff_fields = ["account_code", "sales_zone", "customer_group", "cheques_received", "approved_credit_limit",
			"approved_credit_days", "verified_by", "review_remarks"];
		frm.meta.fields.forEach((df) => {
			if (!df.fieldname || ["Section Break", "Column Break", "Tab Break"].includes(df.fieldtype)) return;
			if (staff_fields.includes(df.fieldname)) {
				frm.set_df_property(df.fieldname, "read_only", status === "Approved" || status === "Rejected" ? 1 : 0);
			} else if (locked && !df.read_only) {
				frm.set_df_property(df.fieldname, "read_only", 1);
			}
		});
		if (status === "Submitted" && !frm.doc.customer_group) {
			frappe.db.get_single_value("Selling Settings", "customer_group").then((g) =>
				g && frappe.db.get_value("Customer Group", g, "is_group").then((r) => !r.message.is_group && frm.set_value("customer_group", g)));
		}
		if (status === "Submitted" && !frm.doc.verified_by) {
			frm.set_value("verified_by", frappe.session.user);
		}
		if (status === "Submitted" && frm.doc.account_mode === "Credit Account") {
			if (!frm.doc.approved_credit_limit && frm.doc.credit_limit_requested) frm.set_value("approved_credit_limit", frm.doc.credit_limit_requested);
			if (!frm.doc.approved_credit_days && frm.doc.credit_days_requested) frm.set_value("approved_credit_days", frm.doc.credit_days_requested);
		}
	},
});

function creg_call(frm, method, args, freeze_message) {
	const run = () =>
		frappe.call({
			method: CREG + method,
			args: Object.assign({ name: frm.doc.name }, args),
			freeze: true,
			freeze_message,
		}).then((r) => {
			frm.reload_doc();
			const res = r.message || {};
			if (res.url) creg_show_link(res);
			return res;
		});
	return frm.is_dirty() ? frm.save().then(run) : run();
}

function creg_show_link(res) {
	const d = new frappe.ui.Dialog({
		title: res.sent ? __("Link sent on WhatsApp") : __("WhatsApp not sent"),
		fields: [
			{
				fieldtype: "HTML",
				options: res.sent
					? `<p>${__("The registration link was sent to the customer's WhatsApp.")}</p>`
					: `<p class="text-danger">${__("WhatsApp failed: {0}", [frappe.utils.escape_html(res.error || "")])}</p>
					   <p>${__("You can copy the link below and send it to the customer yourself.")}</p>`,
			},
			{ fieldtype: "Data", fieldname: "url", label: __("Registration link (one-time, keep private)"), read_only: 1, default: res.url },
		],
		primary_action_label: __("Copy Link"),
		primary_action() {
			frappe.utils.copy_to_clipboard(res.url);
			d.hide();
		},
	});
	d.show();
}

function creg_remarks(frm, title, label, method) {
	frappe.prompt(
		[{ fieldtype: "Small Text", fieldname: "remarks", label, reqd: 1 }],
		(v) => creg_call(frm, method, { remarks: v.remarks }, __("Saving…")),
		title,
		__("Confirm"),
	);
}

function creg_approve(frm) {
	const credit = frm.doc.account_mode === "Credit Account";
	const lines = [
		__("Create customer <b>{0}</b>?", [frappe.utils.escape_html(frm.doc.company_name)]),
		credit
			? __("Credit account: ₹{0} for {1} days.", [format_number(frm.doc.approved_credit_limit || 0), frm.doc.approved_credit_days || 0])
			: __("Advance / Cash account."),
		__("The customer will get an approval message on WhatsApp."),
	];
	frappe.confirm(lines.join("<br>"), () => {
		const go = () =>
			frappe.call({ method: CREG + "approve", args: { name: frm.doc.name }, freeze: true, freeze_message: __("Creating customer…") })
				.then((r) => {
					const res = r.message || {};
					frm.reload_doc();
					frappe.msgprint({
						title: __("Customer created"),
						indicator: "green",
						message: __("Customer {0} created.", [`<a href="/app/customer/${encodeURIComponent(res.customer)}">${frappe.utils.escape_html(res.customer)}</a>`])
							+ (res.sent ? "" : "<br>" + __("Approval WhatsApp was not sent: {0}", [frappe.utils.escape_html(res.error || "")])),
					});
				});
		frm.is_dirty() ? frm.save().then(go) : go();
	});
}
