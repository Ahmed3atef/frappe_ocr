frappe.pages["ocr-inbox"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("OCR Inbox"),
		single_column: true,
	});
	const ocr = frappe.ocr;
	const summary = $('<section class="ocr-summary">')
		.attr("aria-label", __("My OCR activity"))
		.appendTo(page.main);
	const body = $('<div class="ocr-inbox">').appendTo(page.main);
	const open_list = () => frappe.set_route("List", "OCR Job");
	const status = page.add_field({
		fieldname: "status",
		label: __("Status"),
		fieldtype: "Select",
		options: [{ label: __("All statuses"), value: "" }, ...Object.keys(ocr.colors)],
		change: () => refresh(),
	});
	page.set_primary_action(__("New scan"), () => ocr.scan(), "add");
	page.add_inner_button(__("All jobs"), open_list);
	page.add_inner_button(__("Refresh"), () => refresh());
	let generation = 0;

	function show_summary({ counts, approved, corrected, pages, seconds }) {
		const total = Object.values(counts).reduce((n, value) => n + value, 0);
		summary.empty().append($("<strong>").text(__("My OCR activity")));
		const metrics = [
			[__("Jobs"), total],
			[__("Queued or processing"), (counts.Queued || 0) + (counts.Processing || 0)],
			[__("Needs review"), counts["Needs Review"] || 0],
			[__("Failed"), counts.Failed || 0],
			[__("Pages"), pages],
			[__("Processing time"), __("{0} s", [Math.round(seconds)])],
			[__("Approved values"), approved],
			[__("Corrected values"), corrected],
		];
		for (const [label, value] of metrics) {
			summary.append(
				$("<div>").append(
					$("<strong>").text(value),
					$('<span class="text-muted">').text(label)
				)
			);
		}
	}

	async function refresh() {
		const index = ++generation;
		const selected = status.get_value();
		const [stats, jobs] = await Promise.all([
			ocr.call("statistics"),
			frappe.db.get_list("OCR Job", {
				fields: ["name", "file_url", "status", "profile", "progress", "modified"],
				filters: selected ? { status: selected } : {},
				order_by: "modified desc",
				limit: 25,
			}),
		]);
		if (index !== generation) return;
		show_summary(stats);
		body.empty();
		if (!jobs.length) {
			body.append(
				$('<div class="text-muted text-center p-5">').text(
					selected
						? __("No jobs with this status.")
						: __("Start a new scan to read private images and PDFs.")
				)
			);
			return;
		}
		const heading = $('<div class="ocr-inbox-row text-muted">').appendTo(body);
		for (const title of [__("Document"), __("Profile"), __("Status"), __("Updated")]) {
			heading.append($("<span>").text(title));
		}
		for (const job of jobs) {
			const title = job.file_url.split("/").pop();
			const label = ocr.active(job.status)
				? __("{0} · {1}%", [__(job.status), Math.round(job.progress)])
				: __(job.status);
			const row = $('<a class="ocr-inbox-row">').attr(
				"href",
				frappe.utils.get_form_link("OCR Job", job.name)
			);
			row.append(
				$("<span>").append(
					$('<strong dir="auto">').text(title),
					$('<small class="text-muted">').text(job.name)
				),
				$("<span>").text(job.profile || __("Text only")),
				$("<span>").append(
					$('<span class="indicator-pill">').addClass(ocr.colors[job.status]).text(label)
				),
				$('<span class="text-muted">').text(frappe.datetime.str_to_user(job.modified))
			);
			body.append(row);
		}
		if (jobs.length === 25) {
			body.append(
				$('<button type="button" class="btn btn-default btn-sm">')
					.text(__("View all jobs"))
					.on("click", open_list)
			);
		}
	}
	ocr.refresh_inbox = frappe.utils.debounce(() => {
		if (frappe.get_route()[0] === "ocr-inbox") refresh();
	}, 300);
	wrapper.refresh_ocr = refresh;
};

frappe.pages["ocr-inbox"].on_page_show = (wrapper) => wrapper.refresh_ocr();
