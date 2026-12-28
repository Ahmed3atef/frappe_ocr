# CPU benchmarks for Nuqta and Waraqa

Use this test to check the local model before connecting OCR to ERPNext.
It generates synthetic files in a temporary directory and removes them after the test.
The test sends images to a local server. It does not read business documents.

## Managed runtime

Bench installs the Python packages from `pyproject.toml`.
On Linux x86-64, the site installer prepares llama.cpp b13751 under `config/frappe_ocr` in the Bench.
It verifies both model files, starts a shared CPU server and checks its health.
The server listens on a private Unix socket and accepts one inference request at a time.
It uses up to eight CPU threads.
A worker restarts the server on demand after a reboot or process exit.

Give the Bench user write access to its config directory.
A Python build with the `tarfile` data extraction filter is required.
Install the DejaVu Sans font for the synthetic benchmark and searchable PDF export.
The benchmark also requires Pillow with RAQM.

For offline setup, cache the Python packages before installation.
Place the [server archive](https://github.com/ggml-org/llama.cpp/releases/download/b13751/llama-b13751-bin-ubuntu-x64.tar.gz)
in `config/frappe_ocr` with its original filename.
Its SHA-256 digest is `f740b64cefd0de80e83fb9075fad7be447b48fa2e68417ea1158219d8cb97f2c`.
The installer uses model files from `frappe_ocr/models` in the app first.
Place missing models in the same Bench directory as the archive.
If these files are absent, the installer downloads them and verifies their digests before use.

## Run the test

Run this command from the development workspace on a disposable local site with frappe_ocr installed.

```sh
FRAPPE_OCR_BENCHMARK=1 \
    frappe-bench/env/bin/python scripts/run_tests.py --site tutorial.localhost --module frappe_ocr.test_nuqta
tail -4 frappe-bench/logs/frappe_ocr_benchmark.log
```

The [Nuqta client](https://github.com/SalahAlHaismawi/nuqta-ocr) uses the [Q8 model and F16 projector](https://huggingface.co/SalahALHaismawi/Nuqta-Arabic-OCR-0.8B-GGUF/tree/main).
The test limits each response to 512 tokens. It checks text after collapsing whitespace and checks PDF page order.
In Markdown mode, it compares each HTML table cell, including empty cells.
Ordinary test runs skip this benchmark unless you set `FRAPPE_OCR_BENCHMARK=1`.

## Local results

The development container used an Intel Xeon E5-2680 v4 with AVX2, Frappe 15.107.2 and Python 3.11.
Each run used one server slot and the same model pair. The server reported model load times of 1.6 seconds.
These times exclude installation and do not measure a cold disk cache.

| Synthetic document | 4 threads | 8 threads | 8 threads, minimum 64 image tokens |
| --- | ---: | ---: | ---: |
| Arabic PNG | 26.83 s | 15.15 s | 3.87 s |
| Arabic and English JPEG | 25.58 s | 15.82 s | 4.32 s |
| English table PNG | 32.46 s | 23.46 s | 13.24 s |
| Two-page PDF | 51.03 s | 30.75 s | 12.80 s |
| Total | 135.90 s | 85.18 s | 34.23 s |

The first two columns use one client run each. Both returned identical text and table cells.
Peak server memory from Linux VmHWM was 1.90 GiB in both runs.
The PDF repeats the two text samples. Its pages are short invoice excerpts.
These timings do not predict full-page throughput.
A separate eight-thread Frappe test passed all four checks in 83.23 seconds with the default image settings.

The third run used the Frappe test with `--image-min-tokens 64`.
It failed because the model reversed all table columns, including the headers.
Keep the default image settings and start with eight threads on this machine.
Match table columns by verified headers before using the values in ERPNext.

## Numeric stress test

A separate one-off check used 30 synthetic two-line excerpts with the lower token setting.
Each excerpt had a six-digit invoice number and an amount with two decimal places.
Ten used Arabic labels and Arabic-Indic digits, ten used Arabic labels and Western digits, and ten used English labels and Western digits.
Each group included clean, blurred, downscaled and rotated images.

- Invoice numbers matched exactly in 29 of 30 excerpts.
- Amounts matched exactly in 21 of 30 excerpts. Accepting the Arabic decimal separator in place of the period raised this to 24.
- All nine amount differences occurred in the Arabic-Indic group. Six remained after separator conversion.
- Two failed amounts also failed with the default image settings. For example, the model read `٣٨٢.٧٨` as `٣٨٢٠٧٨`.

Do not infer missing decimal points or strip leading zeros.
Show the original image during review and compare totals with ERPNext calculations.
The sample set cannot establish accuracy on real invoices.
Test anonymized supplier documents before enabling automatic field mapping.

## Optional Waraqa v1

Waraqa uses four CPU threads at most. Its [model repository](https://huggingface.co/ieasybooks-org/waraqa) supplies six ONNX files totaling about 224 MB.
For offline setup, place `v1.onnx`, `lines.onnx`, `layout.onnx`, `couplets.onnx`, `english.onnx` and `tables.onnx` under `config/frappe_ocr/waraqa-v1` in the Bench.
The exact revision and SHA-256 digests are in [the Waraqa adapter](frappe_ocr/engine/waraqa.py).

One local four-thread run took 3.10 seconds for the Arabic excerpt including model load, 0.97 seconds for the mixed excerpt and 1.18 seconds for the table.
The mixed text matched. The Arabic invoice number lost a leading zero. The table had reversed columns and character errors.
These are short synthetic samples. Keep manual review enabled for numbers and financial documents.

## Business form comparison

The [business form test](frappe_ocr/integrations/test_business_ocr.py) draws an English invoice,
an Arabic invoice, an Arabic expense receipt and a bilingual bank transaction. All data is synthetic.
Both engines read copies of the same RGB images. Each invoice has two item rows.
The invoices use 1040 × 980 pixels. The other forms use 1040 × 580 pixels.
The renderer needs DejaVu Sans, DejaVu Sans Bold and Pillow with RAQM for Arabic text.

### Run the comparison

Cache both models first. The benchmark calls the local engine adapters directly.
It does not change the site engine, enable Waraqa for users or create ERPNext records.

From the development workspace, run the following commands on a disposable local site.

```sh
FRAPPE_OCR_COMPARE=1 \
    frappe-bench/env/bin/python scripts/run_tests.py --site tutorial.localhost \
    --module frappe_ocr.integrations.test_business_ocr
tail -8 frappe-bench/logs/frappe_ocr_benchmark.log
```

The ordinary app test suite checks all expected values against the reference transcription.
The optional comparison checks that each engine returns text. It logs the field scores and synthetic
transcriptions. A successful test can include incorrect values.

### How to read the scores

The test uses Markdown mode for invoices and receipts and as-written mode for the bank transaction.
It runs field extraction with the starter mappings. It skips matching against local records so the
scores do not depend on the site's suppliers, employees or items.

- **Exact** counts expected values that match after the app normalizes digits, dates, currencies and amounts.
  Each field must match its target field name and row number. Leading zeros and decimal places count.
- **Missed** lists expected fields with missing or different values. A missing row loses all its fields.
- **Extra** lists unexpected populated fields separately. Check this list even when all expected values match.
- **Seconds** measures each engine call. It excludes rendering the sample, extracting fields and saving drafts.
  Nuqta uses the running server. The first Waraqa call includes loading the cached models.

### Local results after decimal parsing

One local run used eight Nuqta threads and four Waraqa threads. Neither engine produced extra populated fields.

| Generated form | Nuqta exact | Nuqta time | Waraqa exact | Waraqa time |
| --- | ---: | ---: | ---: | ---: |
| English invoice | 15/15 | 43.91 s | 8/15 | 4.45 s |
| Arabic invoice | 15/15 | 48.96 s | 14/15 | 1.77 s |
| Arabic expense receipt | 4/4 | 38.30 s | 4/4 | 1.15 s |
| Bilingual bank transaction | 5/5 | 33.57 s | 5/5 | 1.19 s |
| **Total** | **39/39** | **164.74 s** | **31/39** | **8.56 s** |

### Findings

Waraqa returned `01234.` for the Arabic invoice number `001234`. Verify leading zeros before applying a draft.
Nuqta reversed the English table columns together with their headings. Matching by heading preserved
the item values. Waraqa read `Qty` as `٩ty` and `VAT` as `٧AT`. It also changed item codes and read
the rate `70.00` as `70٠٥0`. The normalized value was `70050`. A correct grand total alone cannot
confirm that individual items are correct.

Waraqa's Markdown exporter places a backslash before some decimal points in table cells.
The parser now reads a numeric cell such as `125\.25` as `125.25` and preserves the original transcription.
Replaying the first English invoice output recovered three fields, raising the score from 5 to 8 of 15.
The parser does not infer missing decimal points or repair uncertain identifiers.

Keep Nuqta as the default for invoices and review all financial values. Use a larger set of anonymized
documents to evaluate production accuracy. These four clean forms do not cover camera distortion,
stamps, handwriting or the range of layouts used by real suppliers.
