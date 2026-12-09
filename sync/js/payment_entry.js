// frappe.ui.form.on('Payment Entry', {
//     refresh(frm) {
//         frm.add_custom_button(__('Send via WhatsApp'), function () {
//             frappe.call({
//                 method: 'sync.payment_entry.send_whatsapp_on_payment_submit',  // You need to create this method
//                 args: {
//                     doc: frm.doc.name
//                 },
//                 callback(r) {
//                     if (r.message) {
//                         frappe.msgprint(r.message.message || "WhatsApp response received.");
//                     }
//                 }
//             });
//         });
//     }
// });


frappe.ui.form.on('Payment Entry', {
    refresh(frm) {
        if (frm.doc.docstatus === 1) {
            frm.add_custom_button(__('Send via WhatsApp'), function () {

                frappe.confirm(
                    __('Are you sure you want to send this Payment Entry via WhatsApp?'),
                    function () {
                        frappe.call({
                            method: 'sync.payment_entry.send_payment_whatsapp_manual',
                            args: {
                                docname: frm.doc.name
                            },
                            freeze: true,
                            freeze_message: __('Sending WhatsApp message...'),

                            callback(r) {
                                if (r.message) {
                                    frappe.msgprint({
                                        title: __('WhatsApp Status'),
                                        message: r.message.message,
                                        indicator: r.message.status === 'Sent' ? 'green' : 'orange'
                                    });
                                }
                            }
                        });
                    }
                );

            }, __('Actions'));
        }
    }
});