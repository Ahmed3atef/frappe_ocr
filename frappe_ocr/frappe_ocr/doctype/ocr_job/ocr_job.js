(() => {
	frappe.ui.form.on("OCR Job", {
		refresh(frm) {
			frm.disable_save();
			const { doc } = frm;
			const ocr = frappe.ocr;
			const ready = ["Needs Review", "Completed"].includes(doc.status);
			const change = async (method) => {
				await ocr.call(method, { name: doc.name });
				return frm.reload_doc();
			};
			const status = doc.engine
				? __("{0} · {1}", [__(doc.status), frappe.utils.escape_html(doc.engine)])
				: __(doc.status);
			frm.page.set_indicator(status, ocr.colors[doc.status]);
			if (ocr.active(doc.status) || doc.export_status === "Queued") {
				frm.add_custom_button(__("Refresh"), () => frm.reload_doc());
			}
			if (doc.export_status === "Queued") {
				frm.add_custom_button(__("Cancel PDF export"), () => change("cancel"));
			}
			if (ocr.active(doc.status)) {
				frm.dashboard.show_progress(
					__("Reading pages"),
					doc.progress,
					__("{0} of {1} pages", [doc.processed_pages, doc.total_pages])
				);
				frm.add_custom_button(__("Cancel scan"), () =>
					frappe.confirm(__("Cancel this scan?"), () => change("cancel"))
				);
			}
			if (["Failed", "Cancelled"].includes(doc.status)) {
				frm.add_custom_button(__("Retry"), () => change("retry"));
			}
			if (ready) {
				frm.add_custom_button(__("Review"), () => review_job(frm));
				frm.change_custom_button_type(__("Review"), null, "primary");
				if (doc.status === "Needs Review") {
					frm.add_custom_button(__("Complete"), () =>
						frappe.confirm(__("Finish reviewing without applying values?"), () =>
							change("complete")
						)
					);
				}
				if (doc.profile) {
					frm.add_custom_button(__("Extract fields again"), () =>
						frappe.confirm(
							__(
								"Replace field corrections and approvals using the current profile?"
							),
							() => change("reextract")
						)
					);
				}
				if (doc.profile && doc.review_values?.length) {
					const label = doc.reference_name ? __("Update draft") : __("Create draft");
					frm.add_custom_button(label, () => {
						if (!doc.review_values.some((row) => row.approved)) {
							return frappe.msgprint(
								__("Approve the values to apply in Review first.")
							);
						}
						frappe.confirm(__("Apply approved values to a draft?"), async () => {
							const target = await ocr.call("apply", {
								name: doc.name,
								expected_modified: doc.modified,
							});
							await frm.reload_doc();
							frappe.set_route("Form", target.doctype, target.name);
						});
					});
				}
			}
			if (doc.target_name) {
				frm.add_custom_button(__("Open document"), () =>
					frappe.set_route("Form", doc.target_doctype, doc.target_name)
				);
			}
			if (ready || doc.status === "Applied") {
				add_exports(frm, change);
				const first = doc.pages[0];
				const panel = $('<div class="ocr-preview">').append(
					source_panel(doc, first.page_number),
					$('<pre dir="auto">').text(first.corrected_text || first.raw_text)
				);
				frm.get_field("review_preview").set_value(panel);
			}
		},
	});

	function source_panel(doc, number) {
		const panel = $('<div class="ocr-original">');
		const path = doc.file_url;
		if (!path?.startsWith("/private/files/")) return panel;
		const url = encodeURI(path).replace(/#/g, "%23").replace(/\?/g, "%3F");
		const link = $('<a target="_blank" rel="noopener noreferrer">')
			.attr("href", url)
			.text(__("Open original"));
		panel.append(link);
		if (/\.pdf$/i.test(path)) {
			panel.append(
				$('<object type="application/pdf">').attr({
					data: url + "#page=" + number,
					"aria-label": __("Original PDF"),
				})
			);
		} else if (/\.(png|jpe?g|webp)$/i.test(path)) {
			panel.append($("<img>").attr({ src: url, alt: __("Original image") }));
		}
		return panel;
	}

	async function review_job(frm) {
		const job = frm.doc;
		const profiles = await frappe.ocr.call("profiles", { doctype: job.reference_doctype });
		const pages = job.pages.map(({ idx, page_number, corrected_text, raw_text }) => ({
			idx,
			page_number,
			corrected_text: corrected_text || raw_text,
		}));
		const values = (job.review_values || []).map((row) => ({ ...row }));
		const profile = profiles.find((p) => p.name === job.profile);
		if (values.length && profile?.target_doctype) {
			await prepare_review(job, profile.target_doctype, values);
		}
		let current;
		let controls = [];
		const dialog = new frappe.ui.Dialog({
			title: __("Review {0}", [frappe.utils.escape_html(job.name)]),
			size: "extra-large",
			fields: [
				{
					fieldtype: "Select",
					fieldname: "page",
					label: __("Page"),
					options: pages.map((p) => String(p.page_number)),
					default: String(pages[0].page_number),
				},
				{ fieldtype: "HTML", fieldname: "source" },
				{ fieldtype: "Column Break" },
				frappe.ocr.profile_field(
					profiles,
					job.profile,
					false,
					Boolean(job.reference_name)
				),
				frappe.ocr.company_field(job.company),
				{ fieldtype: "HTML", fieldname: "raw" },
				{
					fieldtype: "Small Text",
					fieldname: "text",
					input_class: "ocr-correction",
					label: __("Corrected text"),
				},
				{ fieldtype: "HTML", fieldname: "values" },
			],
			primary_action_label: __("Save review"),
			primary_action() {
				capture();
				const profile = dialog.get_value("profile") || "";
				const corrections = pages.filter(
					(p, i) =>
						p.corrected_text !== (job.pages[i].corrected_text || job.pages[i].raw_text)
				);
				const changed = profile !== (job.profile || "") || corrections.length > 0;
				const save = async () => {
					const args = {
						name: job.name,
						expected_modified: job.modified,
						profile,
						company: dialog.get_value("company"),
						pages: corrections.map(({ idx, corrected_text }) => ({
							idx,
							corrected_text,
						})),
					};
					if (!changed)
						args.values = values.map(({ idx, corrected_value, approved }) => ({
							idx,
							corrected_value,
							approved,
						}));
					await frappe.ocr.call("save_review", args);
					dialog.hide();
					await frm.reload_doc();
				};
				if (changed && values.length) {
					frappe.confirm(
						__(
							"Changing the text or profile replaces field corrections and approvals. Continue?"
						),
						save
					);
				} else {
					return save();
				}
			},
		});

		function capture() {
			if (!current) return;
			current.corrected_text = dialog.get_value("text");
			for (const { row, input, check } of controls) {
				row.corrected_value = input.get_value();
				row.approved = check ? check.get_value() : 0;
			}
		}

		function show_page() {
			capture();
			current = pages.find((p) => p.page_number === Number(dialog.get_value("page")));
			dialog.get_field("source").set_value(source_panel(job, current.page_number));
			const raw = job.pages[current.idx - 1].raw_text;
			dialog
				.get_field("raw")
				.set_value(
					$("<details>").append(
						$("<summary>").text(__("Original transcription")),
						$('<pre class="ocr-raw" dir="auto">').text(raw)
					)
				);
			dialog.set_value("text", current.corrected_text);
			const rows = $('<div class="ocr-review-rows">');
			dialog.get_field("values").set_value(rows);
			controls = values
				.filter((r) => (r.page_number || pages[0].page_number) === current.page_number)
				.map((row) => review_row(rows, row));
			for (const { row, input } of controls) {
				if (!row.items || row.target_field !== "item_code") continue;
				const group = controls.filter(
					(c) => c.row.items && c.row.row_number === row.row_number
				);
				const refresh = () => {
					const code = input.get_value();
					const matches = row.items.filter((item) => code && item.item_code === code);
					const item = matches.length === 1 ? matches[0] : null;
					for (const control of group) control.show_current(item);
				};
				input.df.onchange = refresh;
				input.$input.on("input", refresh);
				refresh();
			}
		}
		dialog.show();
		await dialog.set_value("page", String(pages[0].page_number));
		dialog.get_field("page").df.onchange = show_page;
		show_page();
	}

	async function prepare_review(job, doctype, values) {
		const [profile, draft] = await Promise.all([
			frappe.xcall("frappe.client.get", { doctype: "OCR Profile", name: job.profile }),
			job.reference_name && job.reference_doctype === doctype
				? frappe.xcall("frappe.client.get", { doctype, name: job.reference_name })
				: null,
			frappe.model.with_doctype(doctype),
		]);
		const references = {
			purchase_order: "Purchase Order",
			purchase_receipt: "Purchase Receipt",
		};
		for (const row of values) {
			const table = row.table_field && frappe.meta.get_docfield(doctype, row.table_field);
			const field = frappe.meta.get_docfield(table?.options || doctype, row.target_field);
			const mapping = profile.mappings.find(
				(m) =>
					(m.table_field || "") === (row.table_field || "") &&
					m.target_field === row.target_field
			);
			row.compare = mapping?.conversion === "Compare";
			row.label = __(field?.label || frappe.model.unscrub(row.target_field));
			if (table) row.label = [__(table.label), row.row_number, row.label].join(" / ");
			if (field?.fieldtype === "Link") row.link = field.options;
			else if (!table && doctype === "Purchase Invoice")
				row.link = references[row.target_field];
			if (!draft || !field || field.hidden) continue;
			let record = draft;
			if (table) {
				const children = draft[row.table_field] || [];
				if (
					row.table_field === "items" &&
					frappe.meta.get_docfield(table.options, "item_code")
				) {
					row.items = children;
					continue;
				} else {
					record = children[row.row_number - 1];
				}
			}
			row.existing = record?.[row.target_field];
		}
	}

	function review_row(parent, row) {
		const block = $('<div class="ocr-review-row">').appendTo(parent);
		block.append(
			$("<strong>").text(row.label || row.target_field),
			$('<span class="text-muted" dir="auto">').text(row.source_text)
		);
		const existing = $('<span dir="auto">').appendTo(block);
		function show_current(item) {
			const value = row.items ? item?.[row.target_field] : row.existing;
			existing.empty().toggle(value != null && value !== "");
			if (value != null && value !== "") {
				existing.text(
					item
						? __("Current value for {0}: {1}", [item.item_code, value])
						: __("Current value: {0}", [value])
				);
			}
		}
		show_current();
		if (row.warning || row.validation_status) {
			block.append($("<span>").text(row.warning || __(row.validation_status)));
		}
		const control = (fieldtype, label, value, options) => {
			const field = frappe.ui.form.make_control({
				parent: block,
				df: {
					fieldtype,
					options,
					label,
					fieldname: fieldtype.toLowerCase() + "_" + row.idx,
					input_class: "ocr-correction",
				},
				render_input: true,
			});
			field.set_input(value);
			return field;
		};
		const input = control(
			row.link ? "Link" : "Data",
			row.compare ? __("Expected total") : __("Proposed value"),
			row.corrected_value || row.extracted_value,
			row.link
		);
		const check = row.compare ? null : control("Check", __("Approve"), row.approved);
		return { row, input, check, show_current };
	}

	function add_exports(frm, change) {
		const job = frm.doc;
		const text = job.pages.map((p) => p.corrected_text || p.raw_text).join("\n\n");
		const download = (data, extension) => {
			const url = URL.createObjectURL(
				new Blob([data], { type: "text/plain;charset=utf-8" })
			);
			const link = document.createElement("a");
			link.href = url;
			link.download = job.name + "." + extension;
			link.click();
			setTimeout(() => URL.revokeObjectURL(url), 1000);
		};
		const button = (label, handler) => frm.add_custom_button(label, handler, __("Export"));
		button(__("Text"), () => download(text, "txt"));
		if (job.mode === "markdown") button(__("Markdown"), () => download(text, "md"));
		button(__("JSON"), () =>
			download(
				JSON.stringify({ pages: job.pages, values: job.review_values }, null, 2),
				"json"
			)
		);
		if (job.searchable_pdf?.startsWith("/private/files/")) {
			button(__("Searchable PDF"), () =>
				window.open(job.searchable_pdf, "_blank", "noopener")
			);
		} else if (job.export_status !== "Queued") {
			button(__("Searchable PDF"), () => change("export_pdf"));
		}
	}
})();
