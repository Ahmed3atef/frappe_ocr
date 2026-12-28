# Frappe OCR user guide

## Your first scan

Frappe OCR reads text from an image or PDF. You can download the text or use it to fill in an ERPNext document.
Start with **Text only** to practice without creating a business record.

You need a Desk account with the **OCR User** role. Ask your administrator for access if you cannot find **OCR Inbox**.
To work with ERPNext documents, you also need permission to read and create or edit those records.

### Choose where to start

| What you want to do | Where to start |
| --- | --- |
| Copy text from a scan | **OCR Inbox → New scan → Text only** |
| Create a new invoice | **OCR Inbox → New scan → Purchase Invoice** |
| Fill in an existing draft | Open the saved draft and use its **OCR** menu. |

### Read a practice invoice

1. Save the [practice invoice](practice-invoice.png) to your computer.
2. In the Desk search bar, enter **OCR Inbox** and open it.
3. Select **New scan**.
4. Set **OCR Profile** to **Text only**.
5. Select **Nuqta** under **OCR engine**.
6. Set **Reading mode** to **As written**.
7. Select **Choose files** and upload the practice image.

The upload is private. Frappe creates an **OCR Job** to track the scan. A single upload opens the job.
If you leave the page, find the file in **OCR Inbox**. Select **Refresh** to check progress.

### Check the result and download it

1. When the status is **Needs Review**, select **Review**.
2. Compare the text with the image. Use **Open original** for a larger view.
3. Check invoice number `000492` and grand total `690.58`. Keep all three leading zeros.
4. If needed, edit **Corrected text**. Use **Page** to check each page of a longer file.
5. Select **Save review**.
6. Choose **Export → Text** to download the saved text.
7. Select **Complete** and confirm to finish without writing to ERPNext.

## Create or update a draft

An **OCR Profile** tells the app which fields to look for and which record to fill in.
For example, **Purchase Invoice** reads a supplier invoice. **Employee** fills in employee details without creating a login.

### Start a new purchase invoice

1. Open **OCR Inbox → New scan**.
2. Choose **Purchase Invoice** under **OCR Profile**.
3. Select the correct **Company** and choose **Nuqta**.
4. Set **Reading mode** to **Markdown and tables**.
5. Select **Choose files** and upload the invoice.

For practice, use the sample and stop after **Save review**. The sample supplier and items are fictional.

### Update a saved draft instead

Open the existing document in ERPNext and save any pending changes. Choose one method.

- **File already attached** — Select **OCR → Read attachment**. Choose a **Private attachment** and select **Start scan**.
- **File on your computer** — Select **OCR → Upload and read**. Select **Choose files** and upload one file.

Use **OCR → History** on the draft to find earlier scans. Avoid editing the draft while the scan runs.

### Review the fields

Open **Review** when the job reaches **Needs Review**.

**Correct the text first.** Changing the text or profile replaces field corrections and approvals.
Save those changes, then reopen **Review** before you approve any values.

1. Check the company and profile.
2. Check each **Proposed value** against the source. On an existing draft, compare it with the current value.
3. Use the link picker to select the correct supplier and items. Check each item code, quantity, unit and rate.
4. Select **Approve** for each value you want to apply. Leave uncertain values unchecked.
5. Verify **Expected total**. ERPNext calculates the total and checks it automatically.
6. Select **Save review**.

### Apply the approved values

For a real document, select **Create draft** or **Update draft** and confirm.
The app attaches the source file and opens the saved document. It does not submit the document.
After the job shows **Applied**, select **Open document** to return to the record.

## Scan options and troubleshooting

### Choose scan settings

| Setting | When to use it |
| --- | --- |
| **Automatic** | Use the site’s default profile or keyword matching, if configured. Choose a specific profile for tables. |
| **OCR engine** | Use **Nuqta** for invoices. **Waraqa** is a faster option if enabled. Check numbers carefully with either engine. |
| **Reading mode** | Use **As written** for plain text or **Markdown and tables** for line items. **Identity document** requires Nuqta. |
| **Pages** | Leave blank for all pages. Enter `1-3, 5` for pages 1, 2, 3 and 5. |
| **Ignore embedded PDF text** | Select this if the PDF’s existing text differs from the visible page. |
| **Read part of each page** | Enter left, top, right and bottom as fractions. For the top half, use `0, 0, 1, 0.5`. |

The inbox accepts PDF, JPEG, PNG, WebP and TIFF files. Upload several files together to create a separate job for each file.

### Choose an export

Use **Export → Text** for plain text or **Export → JSON** for pages and review values.
**Markdown** is available for scans made with **Markdown and tables**.
For a single-column scan, keep one corrected line per original line.
Select **Export → Searchable PDF** to start processing. When the export finishes, select it again to open the file.

### Resolve a problem

| What you see | What to do |
| --- | --- |
| **Queued** or **Processing** | Select **Refresh**. If the job stays queued, give its job number to your administrator. |
| **Failed** or **Cancelled** | Check **Error Message**. Select **Retry** to resume. Completed pages are kept. |
| No **OCR** menu | Save the draft. Check your edit permission and ask whether a profile allows updates. |
| No proposed fields | Check the profile. **Text only** produces a transcription. For missing table rows, rescan with **Markdown and tables**. |
| Missing or ambiguous value | Check the original. Enter dates as `YYYY-MM-DD`. Confirm required values before applying. |
| Totals differ | Check decimal points, quantities, rates, taxes and discounts. Resolve the difference before applying again. |
| The profile changed | Select **Extract fields again**. This replaces field corrections and approvals. Review the new values. |
| The draft changed | Reopen the latest draft and start a new scan from its **OCR** menu. |

## Practice invoice

Use this fictional invoice to try the first scan. Save the image below or use the supplied PNG file.

![Practice invoice from Cedar Stationery with two items and a grand total of 690.58 EGP](practice-invoice.png)

### Check your results

The invoice date is 15 April 2026. The first line has two units of `INK-10` at `125.25` each.
The second line has five units of `A4-80` at `70.00` each. The subtotal is `600.50` and VAT is `90.08`.

If the app reads `70.00` as `70050`, correct the rate even when the grand total looks right.
