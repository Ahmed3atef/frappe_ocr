# Frappe OCR

Read private PDFs and images on a local CPU. Review the text, export a document or apply approved values to a draft.
[Nuqta](https://github.com/SalahAlHaismawi/nuqta-ocr) is the default engine. [Waraqa](https://github.com/ieasybooks/waraqa) is optional.
The app works with Frappe alone and adds starter profiles for installed ERPNext and HRMS DocTypes.

## Install

Tested with Frappe 15 on Linux x86-64. Use a current Python 3.10 or later with the tarfile data filter.
The server needs a writable Bench config directory and permission to run local executables.
Install DejaVu Sans for searchable PDF export. The benchmark needs a Pillow build with RAQM support.

From the Bench directory, substitute the app repository URL and site name.

```sh
bench get-app "$FRAPPE_OCR_REPOSITORY" --branch develop
bench --site "$SITE" install-app frappe_ocr
```

Bench installs the Python dependencies for both engines when it gets the app.
Site installation verifies the model files and downloads missing Nuqta assets.
It tests the shared llama.cpp service before registering the app.
Repeat only the second command for another site on the same Bench.

For an existing checkout, refresh Python requirements, build the assets and migrate the site.

```sh
bench setup requirements --python frappe_ocr
bench build --app frappe_ocr
bench --site "$SITE" migrate
```

Keep the standard Bench workers running. Page processing and PDF export use the long queue by default.
If you configure a custom queue named `ocr`, start a worker for it. The app selects it automatically.
Attachment automation also uses the default queue. The daily retention task requires the scheduler.
Socket.IO delivers progress events. Use Refresh on the job if realtime is unavailable.

## Run a scan

1. Assign **OCR User** to a Desk user. Give **OCR Manager** to staff who administer settings, profiles and aliases.
2. Open **OCR Settings** and select **Test Nuqta**.
3. Open **Frappe OCR → OCR Inbox → New scan**. Upload one or more private files. Each file gets its own job.
4. Select a profile, Automatic or Text only. Choose a page range or crop if needed.
5. Open the job and select **Review**. Compare each value with the original. Check decimal points, leading zeros and table columns.
6. Save corrections. Changing the transcription or profile replaces the proposed values and resets approvals.
7. Approve individual values and select **Create draft** or **Update draft**. To keep the results without a draft, select **Complete**.

PDF, JPEG, PNG, TIFF and WebP are supported. As-written mode uses embedded PDF text when available.
Select **Ignore embedded PDF text** to force image recognition.
Retry keeps completed pages. Cancelling discards results from unfinished work.
Text and JSON downloads are available after processing. Markdown output also supports a Markdown download.
Searchable PDF export requires a single-column scan with one reviewed line per detected line.

## Choose an engine

To use Waraqa, check **Enable Waraqa** in OCR Settings and save.
A background worker downloads and verifies the six ONNX files. Select **Test Waraqa** to check availability.
The first scan can also prepare missing files. Model downloads require internet access unless the files are cached.
Inference stays local. Disabling Waraqa preserves the shared cache for other sites.

The scan selection overrides the profile engine. An empty profile engine uses the site default.
Waraqa supports as-written, bare Arabic and Markdown modes. Identity document mode requires Nuqta.
Automatic classification uses the configured keyword lists after transcription. It does not rerun OCR with a new engine.
Use an explicit profile for invoices that require Markdown tables.

See [CPU setup and benchmark results](CPU_BENCHMARK.md) for offline installation and accuracy limits.

## Map business documents

Open **OCR Profile** and choose a target DocType. Set create and update permissions.
Enter alternative source labels separated by `|` and the matching field names.
For child rows, specify the parent table field and the child field. Enable table extraction.
Use **Compare** on calculated totals to check them against the saved draft.
An **OCR Alias** links a source label to a permitted record for one profile.
A unique keyword match selects the best profile when automatic classification is enabled and no default profile is set.

On a saved draft, use **OCR → Read attachment** or **Upload and read**.
Users need access to the private file and the target. Jobs are restricted to their owner by default.
ERPNext validates mandatory fields, accounts, permissions and totals. Profiles may need fields or defaults specific to your site.
The Purchase Invoice profile supports one submitted Purchase Order or Purchase Receipt when creating a linked invoice.
A mismatch rolls back the draft. The app never submits it.

Enable automatic attachment processing on one update profile per target DocType.
For inbound mail, set both the incoming account and email profile in OCR Settings.
Only private supported attachments from received email on that account qualify.
A retention period of zero keeps results. A positive value expires finished, cancelled and failed jobs after the specified days.
Original files and business drafts remain in place.

## Integrate another app

Use authenticated requests under `/api/method/frappe_ocr.api.`. Send mutations with POST.
Pass the File document name in `file_name`. For example, this JSON body starts a text-only job with `create_job`.

```json
{"file_name":"PRIVATE_FILE_ID","profile":"__text__","engine":"Nuqta","page_range":"1-2"}
```

Use the returned job name with `get_job`, `retry`, `cancel`, `export_pdf` or `complete`.
For a mapped job, use `save_review` with the job name and `values` rows containing `idx`, `corrected_value` and `approved`.
Pass the current `modified` value as `expected_modified` when saving or applying a review.
Read the updated job before calling `apply`. Repeated calls return the existing draft.

## License

MIT. See the upstream projects for model and runtime licenses.
