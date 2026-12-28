# Frappe OCR

**New to Frappe OCR?** Read the [user guide](docs/user-guide/USER_GUIDE.md) or open the [printable PDF](docs/user-guide/Frappe-OCR-User-Guide.pdf).
Download the [starter kit](docs/user-guide/Frappe-OCR-Starter-Kit.zip) for the PDF and [practice invoice](docs/user-guide/practice-invoice.png).

Read private PDFs and images on a local CPU. Review the text, export a document or apply approved values to a draft.
[Nuqta](https://github.com/SalahAlHaismawi/nuqta-ocr) is the default engine. [Waraqa](https://github.com/ieasybooks/waraqa) is optional.
The app works with Frappe alone and adds starter profiles for installed ERPNext and HRMS DocTypes.

## Implementation phases

| Phase | Implemented functionality | Verification or remaining work |
| --- | --- | --- |
| 0 | CPU model evaluation | [Synthetic benchmark results](CPU_BENCHMARK.md). Validate on representative business scans before rollout. |
| 1A | Bench dependencies, managed Nuqta runtime and optional Waraqa download | Tested on Linux x86-64. Model assets are shared within a Bench. |
| 1 | Image and PDF input, page selection and embedded text | Local input and PDF tests |
| 2 | Background jobs, progress, cancellation and retry | Local job lifecycle and permission tests |
| 3 | OCR Inbox, source preview, corrections, approvals and exports | Desk review checked with synthetic values |
| 4 | Profile mappings, Arabic digit normalization, dates and link matching | Local extraction and validation tests |
| 5 | Purchase Invoice drafts, purchase references and total checks | Local ERPNext draft tests |
| 6 | Other ERPNext and HRMS mappings | [Coverage by DocType](#starter-profiles-and-local-test-coverage) |
| 7 | Batch scans, classification, aliases, attachment and email processing, searchable PDFs, statistics and retention | Local automation tests. Verify incoming mail and workers in a test environment with your configuration. |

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

### What an OCR Profile does

An **OCR Profile** is a reusable set of instructions for one kind of document.
An **OCR Job** stores the pages, results and review decisions for one scan.
Many jobs can use the same profile.

| Record | Example | Purpose |
| --- | --- | --- |
| User | An HR officer signing in to Desk | Controls access through roles and permissions |
| Employee | An employee whose passport is scanned | Stores the employee's HR details |
| OCR Profile | Employee | Maps passport labels to fields such as `first_name` and `passport_number` |
| OCR Job | One passport scan | Holds the transcription and values awaiting approval |

There is no separate People DocType. Applying the Employee profile does not provision a User or grant roles.
To transcribe a document without mapping it to a business record, choose **Text only**.

### Configure a profile

As an OCR Manager, open **OCR Profile**, choose a name and target DocType, and enable the profile.
Select **Allow Create**, **Allow Update**, or both. These options do not grant underlying DocType permissions.
Choose the recognition mode and optionally override the site engine.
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

### Example — Purchase Invoice

Choose **Purchase Invoice** in **New scan** and select the company. The starter profile uses Markdown mode
to capture item tables. The following examples show how the mapping works.

| Scan text or table content | Target | Conversion | Review action |
| --- | --- | --- | --- |
| `رقم الفاتورة ٠٠١٢٣` or `Invoice No 00123` | `bill_no` | Digits | Verify that `00123` retains the leading zeros. |
| `Supplier: Example Trading` | `supplier` | Link | Confirm the matching Supplier or select an accessible record. |
| `Invoice Date: 2026/05/12` | `bill_date` | Date | Verify `2026-05-12`. Enter ambiguous dates as YYYY-MM-DD. |
| Item and Qty columns | `items.item_code`, `items.qty` | Link, Number | Approve the item and quantity for each row. |
| `Grand Total: ١٬١٥٠` | `grand_total` | Compare | Verify the expected total of 1150. ERPNext calculates the actual total. |

In **Review**, compare the source text to each proposed value. Approve the values to write, then choose
**Save review** and **Create draft**. To update a saved draft, start from its OCR menu.
Correct any total mismatch before retrying. For linked invoices, verify the remaining quantity, unit and rate
against the selected purchase document. Only one Purchase Order or Purchase Receipt can supply the invoice.

### Starter profiles and local test coverage

| Target | Workflow covered by local tests |
| --- | --- |
| Purchase Invoice | Draft creation, including links to a Purchase Order or Purchase Receipt |
| Purchase Receipt, Supplier Quotation, Quotation, Sales Order | Draft creation with item rows |
| Supplier, Employee, Contract | Record creation |
| Customer | Record creation and update |
| Expense Claim | Draft creation and separate extraction of receipts on selected pages |
| Payment Entry, Bank Transaction | Update of an existing draft with accounts already set |

These tests use synthetic transcription text. Check model accuracy separately on representative scans.
For Customer creation, choose a non-group Customer Group and a Territory when site defaults are unsuitable.
Migration adds these links to the original two-field Customer mapping. Customized mappings stay unchanged.

Review shows current values on existing drafts. Item comparisons require one matching item code.
Use the link picker to correct a linked record. **Expected total** is checked automatically when applying the draft.
For separate expense receipts, use one receipt per page or a table with one expense per row.

### Automation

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

## Verify on a local test site

Use a disposable local site with ERPNext, HRMS and a company configured to exercise all starter profiles.
From the Bench directory, replace the example site name with your local test site.

```sh
bench --site test.localhost run-tests --app frappe_ocr --skip-test-records
FRAPPE_OCR_BENCHMARK=1 bench --site test.localhost run-tests --module frappe_ocr.test_nuqta --skip-test-records
```

The second command runs the separate CPU benchmark with the local Nuqta server.

### Compare Nuqta and Waraqa

Prepare the Waraqa models first. On a disposable local site, run the following from the Bench directory.

```sh
FRAPPE_OCR_COMPARE=1 bench --site test.localhost run-tests --module frappe_ocr.integrations.test_business_ocr --skip-test-records
tail -8 logs/frappe_ocr_benchmark.log
```

The test draws four business forms and reads each with both local engines. It checks 39 fields per engine,
including invoice numbers, item quantities, rates, amounts and dates. A passing test confirms the reference
mappings and successful transcription. Check the **exact** counts and missed fields in the log to assess accuracy.
A local run matched 39 of 39 fields with Nuqta and 31 of 39 with Waraqa. These counts apply only to the four generated forms.
See [field comparison results](CPU_BENCHMARK.md#business-form-comparison) for the scoring method and limitations.

Before rollout, repeat the comparison on anonymized scans from your own suppliers. Use the same image,
profile, page range and preprocessing for both engines. Check each proposed field against a verified copy
before correcting it. Count missing rows and extra rows separately. Verify the linked records and calculated
totals in the draft before using it.

## License

MIT. See the upstream projects for model and runtime licenses.
