frappe.listview_settings["Customer Registration"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		const colors = {
			Draft: "gray",
			"Link Sent": "blue",
			Submitted: "orange",
			"Sent Back": "yellow",
			Approved: "green",
			Rejected: "red",
		};
		return [__(doc.status), colors[doc.status] || "gray", "status,=," + doc.status];
	},
};
