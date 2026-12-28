frappe.ui.form.on("OCR Settings", {
	setup(frm) {
		frm.set_query("default_profile", () => ({ filters: { enabled: 1 } }));
	},
	enable_waraqa(frm) {
		if (!frm.doc.enable_waraqa) frm.set_value("default_engine", "Nuqta");
		frm.trigger("engine_options");
	},
	engine_options(frm) {
		const options = frm.doc.enable_waraqa ? ["Nuqta", "Waraqa"] : ["Nuqta"];
		frm.set_df_property("default_engine", "options", options.join("\n"));
	},
	refresh(frm) {
		frm.trigger("engine_options");
		const test = async (engine) => {
			if (frm.is_dirty()) return frappe.msgprint(__("Save OCR Settings before testing."));
			const { status, model, threads } = await frappe.ocr.call("health", { engine });
			if (engine === "Waraqa" && status === "not installed") {
				frappe.msgprint({
					title: __("Waraqa is not installed yet"),
					indicator: "orange",
					message: __(
						"Setup runs in the background. Refresh OCR Settings and test Waraqa again in a few minutes."
					),
				});
				return;
			}
			frappe.msgprint({
				title:
					status === "ok"
						? __("{0} is ready", [engine])
						: __("{0} is unavailable", [engine]),
				indicator: status === "ok" ? "green" : "red",
				message: __("{0} · {1} CPU threads", [frappe.utils.escape_html(model), threads]),
			});
		};
		frm.add_custom_button(__("Test Nuqta"), () => test("Nuqta"));
		if (frm.doc.enable_waraqa) frm.add_custom_button(__("Test Waraqa"), () => test("Waraqa"));
		if (frm.doc.enabled) frm.add_custom_button(__("New scan"), () => frappe.ocr.scan());
	},
});
