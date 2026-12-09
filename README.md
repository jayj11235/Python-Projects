# Scanning and Edge Check-In

These Windows tools turn a folder of scanned PDFs into an HTML review report. An operator reviews the extracted fields, saves corrections, and uses Microsoft Edge to fill the portal’s check-in form and attach the matching PDF. The operator verifies the form and clicks **Check In** in the portal.

## Setup

Install Python 3.11 or later and make sure `python` runs from Command Prompt. The connected check-in workflow also needs Microsoft Edge, an existing portal sign-in, and permission to enable Edge remote debugging. The helper is configured for the existing document portal and check-in profile.

For **batch extraction and measurement**, install:

```cmd
python -m pip install pypdfium2 Pillow zxing-cpp
```

For **connected check-in**, install:

```cmd
python -m pip install --upgrade playwright
```

## Admin workflow

1. Run [`start_scanning.cmd`](outputs/start_scanning.cmd) and select a document type.
2. Choose **Extract a batch**. Pick the folder containing the PDFs and where to save the HTML report.
3. Review the report totals and previews, then give the operator the report and access to its matching PDFs.

Use **Measure a sample PDF** to open a page 1 measurement view for locating fields. The admin launcher also offers **Open review report with Fill in Edge**.

| Document type | Extracted fields |
| --- | --- |
| Receivers | Item Number, Purchase Order, Receipt Date, Receiver Number |
| Routers–Travelers | Work Order, ID, Item Number, Release Date |
| Call Sheets | Call No |
| Shipper-Worksheets | Packslip Number, Customer PO, Order Number |

The report shows PDF, complete, and review counts. Expand a record to check its fields against the scan previews. Missing values and trailing-dash warnings count toward **To review**. For best results, use searchable PDFs. Some Receiver and Routers–Travelers fields also support barcode extraction.

## Operator workflow

1. Open Edge and sign in to the portal. In a separate Edge tab, open `edge://inspect` and enable remote debugging for this browser instance. Keep the signed-in portal open.
2. Run [`check_in_scans.cmd`](outputs/check_in_scans.cmd), choose **Open review report**, and select the HTML report. The launcher detects the document type. If prompted, select the folder containing the matching batch PDFs.
3. Confirm the report says **Edge connected**. Review or correct the fields, then click **Save review**. The helper saves a `_review.json` file beside the report and loads it when you reopen the same report.
4. Click **Ready for entry** for one record. The helper fills the portal form and selects the PDF. When the report says **Form filled**, verify the fields and **Primary File** in Edge, click **Check In**, and wait for portal confirmation before starting the next record.
5. Close the review tab to end the helper session and disable remote debugging when you’re done.

See the [operator instructions](outputs/guides/scanning_operator_instructions.txt) for the full walkthrough.

## Check-in-only distribution

Share these four files and keep their relative paths together:

```text
check_in_scans.cmd
scripts/
  scanning_menu.py
  edge_form_helper.py
  review_batch.py
```

The operator also needs the batch’s HTML report and access to the matching PDFs. Include the matching `_review.json` beside the report when handing off a saved review.

## Project layout

| Path | Contents |
| --- | --- |
| [`outputs/`](outputs/) | Windows launchers |
| [`outputs/scripts/`](outputs/scripts/) | Extraction, measurement, report validation, and Edge check-in scripts |
| [`outputs/guides/`](outputs/guides/) | Operator instructions |
| [`outputs/reference/`](outputs/reference/) | Measurement overlays and a demo report |

Keep production scans, generated review reports, saved review files, and portal deployment details in approved locations. Review files contain document metadata, and reports can embed images from the scans.
