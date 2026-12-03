
frappe.ui.form.on("Daily Digest Setting", {

    refresh(frm) {

        if (!frm.doc.enabled) {
            return;
        }

        // Send Now Button
        frm.add_custom_button(__("Send Now"), function () {

            if (frm.is_dirty()) {
                frappe.msgprint(
                    __("Please save the settings before sending.")
                );
                return;
            }

            frappe.confirm(
                __("Do you want to send the Daily Business Digest now?"),
                function () {

                    frappe.call({
                        method: "sync.daily_digest.scheduler.send_now",
                        freeze: true,
                        freeze_message: __("Generating Reports and PDF..."),

                        callback: function (r) {

                            if (!r.exc && r.message) {

                                frappe.msgprint({
                                    title: __("Daily Business Digest"),
                                    indicator: "green",
                                    message: __(
                                        "Email submitted successfully.<br>" +
                                        "Reports Generated: {0}<br>" +
                                        "Report Errors: {1}",
                                        [
                                            r.message.report_count,
                                            (r.message.errors || []).length
                                        ]
                                    )
                                });

                            }
                        }
                    });

                }
            );

        }).addClass("btn-primary");


        // Download PDF Button
        frm.add_custom_button(__("Download PDF"), function () {

            if (frm.is_dirty()) {
                frappe.msgprint(
                    __("Please save the settings before downloading.")
                );
                return;
            }

            const url =
                "/api/method/sync.daily_digest.scheduler.download_pdf";

            window.open(url, "_blank");

        }).css({
            "background-color": "#1b3a60",
            "color": "#ffffff",
            "border-color": "#1b3a60"
        });

    }

});
