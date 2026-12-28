frappe.ui.form.on("OCR Profile", {
	setup(frm) {
		frm.set_query("target_doctype", () => ({ filters: { istable: 0, issingle: 0 } }));
	},
	refresh(frm) {
		if (!frm.is_new() && frm.doc.enabled) {
			frm.add_custom_button(__("Test profile"), () =>
				frappe.ocr.scan(null, false, frm.doc.name)
			);
		}
	},
});
