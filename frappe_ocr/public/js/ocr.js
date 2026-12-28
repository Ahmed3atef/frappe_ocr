frappe.provide("frappe.ocr");

(() => {
	const ocr = frappe.ocr;
	const escape = frappe.utils.escape_html;
	const extensions = [".pdf", ".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff"];
	ocr.call = (method, args) => frappe.xcall("frappe_ocr.api." + method, args);
	ocr.active = (status) => ["Queued", "Processing"].includes(status);
	ocr.colors = {
		Queued: "gray",
		Processing: "blue",
		"Needs Review": "orange",
		Completed: "green",
		Applied: "green",
		Failed: "red",
		Cancelled: "gray",
	};
	ocr.company_field = (company) => ({
		fieldname: "company",
		label: __("Company"),
		fieldtype: "Link",
		options: "Company",
		default: company || frappe.defaults.get_user_default("Company"),
		hidden: !frappe.model.can_read("Company"),
	});
	ocr.profile_field = (profiles, selected, standalone = false, draft = false) => ({
		fieldname: "profile",
		fieldtype: "Select",
		label: __("OCR Profile"),
		options: [
			...(standalone ? [{ label: __("Automatic"), value: "__auto__" }] : []),
			...(draft ? [] : [{ label: __("Text only"), value: standalone ? "__text__" : "" }]),
			...profiles.map(({ name }) => ({ label: escape(name), value: name })),
		],
		default: selected || (standalone ? "__auto__" : ""),
	});

	ocr.scan = async (frm, attachment = false, selectedProfile = "") => {
		if (frm?.is_dirty()) return frappe.msgprint(__("Save your changes before scanning."));
		const [availableProfiles, engines] = await Promise.all([
			ocr.call("profiles", { doctype: frm?.doctype }),
			ocr.call("engines"),
		]);
		const profiles = availableProfiles.filter(
			(p) => !frm || (p.allow_update && p.target_doctype === frm.doctype)
		);
		if (frm && !profiles.length)
			return frappe.msgprint(__("No profile allows updates to this document."));
		const fields = [];
		if (attachment) {
			const files = (frm.get_docinfo().attachments || []).filter(
				(f) =>
					f.is_private &&
					extensions.some((ext) => f.file_name.toLowerCase().endsWith(ext))
			);
			if (!files.length) return frappe.msgprint(__("Attach a private image or PDF first."));
			fields.push({
				fieldname: "file_name",
				fieldtype: "Select",
				label: __("Private attachment"),
				options: files.map((f) => ({ label: escape(f.file_name), value: f.name })),
				reqd: 1,
			});
		}
		fields.push(
			ocr.profile_field(
				profiles,
				selectedProfile || (frm && profiles[0]?.name),
				!frm,
				Boolean(frm)
			),
			{
				fieldname: "engine",
				label: __("OCR engine"),
				fieldtype: "Select",
				options: [
					{ label: __("Use profile or site default"), value: "" },
					...engines.available.map((engine) => ({
						label: escape(engine),
						value: engine,
					})),
				],
				description: engines.available.includes("Waraqa")
					? __("The profile takes priority over the site default ({0}).", [
							escape(engines.default_engine),
					  ])
					: __("An administrator can enable Waraqa in OCR Settings."),
			},
			ocr.company_field(frm?.doc.company),
			{
				fieldname: "mode",
				label: __("Reading mode"),
				fieldtype: "Select",
				options: [
					{ label: __("Default"), value: "" },
					{ label: __("As written"), value: "as-written" },
					{ label: __("Without diacritics"), value: "bare" },
					{ label: __("Markdown and tables"), value: "markdown" },
					{ label: __("Identity document"), value: "id" },
				],
			},
			{
				fieldname: "page_range",
				fieldtype: "Data",
				label: __("Pages"),
				placeholder: __("All pages, or 1-3, 5"),
			},
			{ fieldname: "force_ocr", fieldtype: "Check", label: __("Ignore embedded PDF text") },
			{ fieldname: "crop", fieldtype: "Check", label: __("Read part of each page") },
			{
				fieldname: "region",
				fieldtype: "Data",
				label: __("Left, top, right, bottom"),
				depends_on: "eval:doc.crop",
				default: "0, 0, 1, 1",
				description: __("Use fractions of the page width and height from 0 to 1."),
			}
		);
		const dialog = new frappe.ui.Dialog({
			title: attachment ? __("Read attachment") : __("New scan"),
			fields,
			primary_action_label: attachment ? __("Start scan") : __("Choose files"),
			primary_action(values) {
				const { crop, region, ...args } = values;
				if (crop) {
					const rect = (region || "")
						.split(",")
						.map((part) => (part.trim() ? Number(part) : NaN));
					if (
						rect.length !== 4 ||
						rect.some((v) => !Number.isFinite(v) || v < 0 || v > 1) ||
						rect[0] >= rect[2] ||
						rect[1] >= rect[3]
					) {
						frappe.throw(__("Enter a valid rectangle within the page."));
					}
					args.region = rect;
				}
				if (frm) {
					args.reference_doctype = frm.doctype;
					args.reference_name = frm.docname;
				}
				dialog.hide();
				if (attachment) return queue(args, true);
				upload(args);
			},
		});
		const modes = dialog.get_field("mode").df.options;
		function update_modes() {
			const profile = profiles.find((p) => p.name === dialog.get_value("profile"));
			const engine = dialog.get_value("engine") || profile?.engine || engines.default_engine;
			const waraqa = engine === "Waraqa";
			if (waraqa && dialog.get_value("mode") === "id") dialog.set_value("mode", "");
			dialog.set_df_property(
				"mode",
				"options",
				waraqa ? modes.filter((m) => m.value !== "id") : modes
			);
			dialog.set_df_property(
				"mode",
				"description",
				waraqa ? __("Use Default or As written for Waraqa.") : ""
			);
		}
		dialog.get_field("engine").df.onchange = update_modes;
		dialog.get_field("profile").df.onchange = update_modes;
		dialog.show();
		update_modes();
	};

	async function queue(args, open) {
		const job = await ocr.call("create_job", args);
		if (open) return frappe.set_route("Form", "OCR Job", job.name);
		frappe.show_alert({ message: __("Queued {0}", [escape(job.name)]), indicator: "blue" });
		ocr.refresh_inbox?.();
	}

	function upload(args) {
		const dialog = new frappe.ui.Dialog({
			title: __("Upload private documents"),
			fields: [{ fieldname: "files", fieldtype: "HTML" }],
		});
		dialog.show();
		const uploader = new frappe.ui.FileUploader({
			wrapper: dialog.get_field("files").wrapper,

			allow_multiple: !args.reference_name,
			disable_file_browser: true,
			allow_web_link: false,
			allow_google_drive: false,
			allow_toggle_private: false,
			make_attachments_public: false,
			restrictions: { allowed_file_types: extensions },
			upload_notes: __(
				"Upload PDF, JPEG, PNG, WebP or TIFF. Each file becomes a separate OCR job."
			),
			on_success(file) {
				const files = uploader.uploader.files;
				if (files.every((f) => f.request_succeeded)) dialog.hide();
				return queue({ ...args, file_name: file.name }, files.length === 1);
			},
		});
	}

	let profiles;
	$(document).on("form-refresh", async (event, frm) => {
		if (frm.doctype === "OCR Profile") profiles = null;
		if (
			!frappe.model.can_read("OCR Job") ||
			frm.doctype.startsWith("OCR ") ||
			frm.is_new() ||
			frm.doc.docstatus !== 0 ||
			!frm.perm[0]?.write
		)
			return;
		profiles ||= ocr.call("profiles");
		const targets = await profiles;
		if (!targets.some((p) => p.target_doctype === frm.doctype && p.allow_update)) return;
		frm.add_custom_button(__("Upload and read"), () => ocr.scan(frm), __("OCR"));
		frm.add_custom_button(__("Read attachment"), () => ocr.scan(frm, true), __("OCR"));
		frm.add_custom_button(
			__("History"),
			() =>
				frappe.set_route("List", "OCR Job", {
					reference_doctype: frm.doctype,
					reference_name: frm.docname,
				}),
			__("OCR")
		);
	});
	$(document).on("app_ready", () =>
		frappe.realtime.on("ocr_progress", ({ name }) => {
			ocr.refresh_inbox?.();
			if (
				frappe.get_route()[1] === "OCR Job" &&
				cur_frm?.docname === name &&
				(ocr.active(cur_frm.doc.status) || cur_frm.doc.export_status === "Queued")
			) {
				cur_frm.reload_doc();
			}
		})
	);
})();
