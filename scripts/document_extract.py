"""Create a local HTML verification report from searchable scanning PDFs."""

import argparse
import base64
import json
import re
import sys
from contextlib import closing
from hashlib import sha256
from html import escape
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium

from review_batch import batch_pdfs, content_fingerprint

HEADER_REGION = (385, 39, 610, 144)
ITEM_REGION = (125, 600, 315, 648)
ITEM_BARCODE_REGION = (110, 560, 330, 648)
ITEM_PREVIEW = (25, 565, 330, 650)
PO_PREVIEW = (288, 432, 612, 792)
PO_BARCODE_REGION = (342, 720, 540, 792)
PO_BARCODE_NOTE = "Purchase Order read from the lower-right barcode"
TRAILING_DASHES = "-‐‑‒–—−"

COPY_SCRIPT = """const records = [...document.querySelectorAll("details[data-file]")];
const trailingDashes = __TRAILING_DASHES__;
const completeRecords = new Set();
const completeCount = document.querySelector("#complete-count");
const reviewCount = document.querySelector("#review-count");
document.querySelector("#expand-records").onclick = () => {
    for (const record of records) record.open = true;
};
document.querySelector("#collapse-records").onclick = () => {
    for (const record of records) record.open = false;
};
const reviewStatus = document.querySelector("#review-status");
const batchId = document.querySelector("#review-controls").dataset.batch;
const fields = record => [...record.querySelectorAll("input[data-field]")];
function refresh(record) {
    const inputs = fields(record);
    let missing = false;
    let flagged = false;
    for (const input of inputs) {
        const value = input.value.trim();
        const endsInDash = value.length > 0 && trailingDashes.includes(value.at(-1));
        input.nextElementSibling.disabled = !value;
        document.getElementById(input.getAttribute("aria-describedby")).hidden = !endsInDash;
        input.setAttribute("aria-invalid", String(endsInDash));
        missing ||= !value;
        flagged ||= endsInDash;
    }
    const needsReview = missing || flagged;
    if (needsReview) completeRecords.delete(record);
    else completeRecords.add(record);
    record.toggleAttribute("data-review-warning", flagged);
    if (!record.dataset.formFilled) {
        record.querySelector(".record-status").textContent = needsReview ? "Needs review" : "Values available";
    }
}
function refreshCounts() {
    completeCount.textContent = completeRecords.size.toLocaleString("en-US");
    reviewCount.textContent = (records.length - completeRecords.size).toLocaleString("en-US");
}
document.addEventListener("input", event => {
    if (event.target.matches("input[data-field]")) {
        refresh(event.target.closest("details"));
        refreshCounts();
    }
});
document.addEventListener("click", async event => {
    const button = event.target.closest("button[data-copy]");
    if (!button || button.disabled) return;
    const input = button.previousElementSibling;
    const status = button.closest("details").querySelector(".copy-status");
    try {
        await navigator.clipboard.writeText(input.value.trim());
        status.textContent = button.dataset.copy + " copied.";
    } catch {
        input.focus();
        input.select();
        let copied = false;
        try {
            copied = document.execCommand("copy");
        } catch {
            // Keep the value selected for the keyboard shortcut.
        }
        status.textContent = copied
            ? button.dataset.copy + " copied."
            : "Value selected. Press Ctrl+C (Command+C on Mac) to copy.";
    }
});
document.querySelector("#save-review").onclick = () => {
    const review = records.map(record => ({
        file: record.dataset.file,
        values: Object.fromEntries(fields(record).map(input => [input.dataset.field, input.value.trim()])),
        ready: fields(record).every(input => input.value.trim())
    }));
    const blob = new Blob([JSON.stringify({version: 1, batch: batchId, review}, null, 2)],
        {type: "application/json"});
    const link = document.createElement("a");
    const url = URL.createObjectURL(blob);
    link.href = url;
    link.download = document.querySelector("#review-controls").dataset.saveName;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    reviewStatus.textContent = "Review file downloaded. Keep it with this report and load it when you return.";
};
document.querySelector("#load-review").onchange = async event => {
    const file = event.target.files[0];
    if (!file) return;
    try {
        const saved = JSON.parse(await file.text());
        if (saved.version !== 1 || saved.batch !== batchId || !Array.isArray(saved.review)) {
            throw new Error("This review file belongs to a different batch.");
        }
        const byFile = new Map(saved.review.map(entry => [entry.file, entry]));
        for (const record of records) {
            const entry = byFile.get(record.dataset.file);
            if (!entry) continue;
            for (const input of fields(record)) {
                const value = entry.values?.[input.dataset.field];
                if (typeof value === "string") input.value = value;
            }
            refresh(record);
        }
        refreshCounts();
        reviewStatus.textContent = "Saved review loaded.";
    } catch (error) {
        reviewStatus.textContent = "Could not load review: " + error.message;
    } finally {
        event.target.value = "";
    }
};
records.forEach(refresh);
refreshCounts();""".replace("__TRAILING_DASHES__", json.dumps(TRAILING_DASHES))
COPY_SCRIPT_HASH = base64.b64encode(sha256(COPY_SCRIPT.encode("utf-8")).digest()).decode("ascii")

REPORT_START = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="scanning-batch-folder" content="__BATCH_FOLDER__">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'sha256-__COPY_HASH__'">
<title>__REPORT_TITLE__</title>
<style>
body { font: 16px system-ui, sans-serif; margin: 2rem auto; max-width: 64rem; padding: 0 1rem; color: #182433; background: #f6f8fa; }
details { background: white; border: 1px solid #d9e0e8; border-radius: 8px; margin: .6rem 0; padding: .8rem 1rem; }
summary { cursor: pointer; font-weight: 600; overflow-wrap: anywhere; }
dl { display: grid; grid-template-columns: repeat(auto-fit,minmax(10rem,1fr)); gap: .7rem; }
dt, figcaption { color: #42536a; font-size: .9rem; }
dd { margin: .2rem 0; font-weight: 600; display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }
dd input { min-width: 0; width: 9rem; max-width: 100%; font: inherit; }
dd input::placeholder { color: #b42318; opacity: 1; }
dd input[aria-invalid="true"] { background: #fff1c6; border: 2px solid #965900; }
.field-warning { flex-basis: 100%; color: #623700; font-size: .85rem; }
details[data-review-warning] .record-status { background: #fff1c6; color: #623700; padding: .1rem .35rem; }
.review-controls { background: white; padding: .8rem; border-radius: .5rem; }
button[data-copy] { font: inherit; font-size: .85rem; padding: .2rem .5rem; cursor: pointer; }
button[data-copy]:disabled { cursor: default; }
.copy-status { color: #42536a; font-size: .9rem; margin: 0 0 .5rem; }
.copy-status:empty { margin: 0; }
.clips { display: flex; flex-wrap: wrap; gap: 1rem; }
figure { margin: 0; }
.measure { position: relative; width: fit-content; max-width: 100%; }
.measure svg { display: none; position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
figure:has(.grid-toggle:checked) .measure svg { display: block; }
.measure line { stroke: #0073ba; stroke-width: .5; stroke-dasharray: 2 2; }
.measure text { fill: #004e82; font: 8px system-ui, sans-serif; paint-order: stroke; stroke: white; stroke-width: 2; }
img { display: block; max-width: 100%; height: auto; border: 1px solid #d9e0e8; }
</style>
<main><h1>__REPORT_TITLE__</h1>
<p aria-live="polite"><strong>__PDF_COUNT__</strong> PDFs ·
<strong id="complete-count">—</strong> complete · <strong id="review-count">—</strong> to review</p>
<p id="edge-connection" role="status" style="background:#fff1c6;color:#623700;padding:1rem;font-weight:700;border-left:5px solid #965900">
Review only · Edge not connected. Open this report with Check In Scans to fill the portal.
</p>
<p>Expand a filename to compare the extracted values with the scan.</p>
<p><button type="button" id="expand-records">Expand all</button>
<button type="button" id="collapse-records">Collapse all</button></p>
"""

FIELD_LABELS = {
    "item_number": "Item Number",
    "purchase_order": "Purchase Order",
    "receipt_date": "Receipt Date",
    "receiver": "Receiver Number",
}
SHIPPER_FIELDS = {
    "packslip_number": "Packslip Number",
    "customer_po": "Customer PO",
    "order_number": "Order Number",
}
SHIPPER_HEADER_BOX = (5.46, 0.18, 8.10, 1.03)
SHIPPER_ORDER_BOX = (0.21, 3.00, 1.13, 3.77)
SHIPPER_PO_VALUE_BOX = (6.44, 0.67, 8.03, 0.91)
SHIPPER_ORDER_VALUE_BOX = (0.23, 3.34, 0.95, 3.55)
SHIPPER_LABELS = {
    "packslip_number": r"Pack[ 	]*slip(?:[ 	]+(?:Number|No\.?|#))?",
    "customer_po": r"Cust(?:omer)? *\.? *P *\.? *O\.?",
    "order_number": r"Order(?:[ 	]+(?:Number|No\.?|#))?",
}
CALL_FIELDS = {"call_no": "Call No"}
CALL_NO_BOX = (6.95, 1.90, 8.16, 2.23)
ROUTER_FIELDS = {
    "work_order": "Work Order",
    "id": "ID",
    "item_number": "Item Number",
    "release_date": "Release Date",
}
# Measured on page 1, in Letter-page inches from the top-left corner.
ROUTER_TEXT_BOXES = {
    "work_order": (1.31, 1.62, 2.05, 1.82),
    "id": (1.30, 1.78, 2.04, 1.99),
    "item_number": (1.30, 1.98, 2.90, 2.15),
    "release_date": (7.27, 1.83, 7.90, 2.00),
}
ROUTER_BARCODE_BOXES = {
    "id": (6.87, 0.27, 8.28, 0.95),
    "item_number": (2.16, 0.25, 3.43, 1.00),
}
ROUTER_PREVIEWS = (
    ((0.25, 1.45, 3.02, 2.27), "Work Order, ID and Item Number"),
    ((6.1, 1.65, 8.15, 2.12), "Release Date"),
    (ROUTER_BARCODE_BOXES["id"], "ID barcode"),
    (ROUTER_BARCODE_BOXES["item_number"], "Item Number barcode"),
)
LABELS = {
    "receiver": r"Receiver",
    "receipt_date": r"Receipt\s+Date",
    "purchase_order": r"Purchase\s+Order",
}
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
DATE = re.compile(r"(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}[-/]\d{1,2}[-/]\d{1,2})")


def read_regions(document, index, regions):
    # The regions use top-left coordinates on the Letter reference overlay.
    with closing(document[index]) as page:
        width, height = page.get_size()
        with closing(page.get_textpage()) as text:
            return [
                text.get_text_bounded(
                    left * width / 612, height - bottom * height / 792,
                    right * width / 612, height - top * height / 792,
                )
                for left, top, right, bottom in regions
            ], text.count_chars() > 0


def header_values(text):
    text = "\n".join(text.splitlines())
    values = {}
    for field, label in LABELS.items():
        pattern = DATE if field == "receipt_date" else IDENTIFIER
        inline_label = label.replace(r"\s+", r"[ 	]+")
        hits = re.findall(rf"^[ 	]*{inline_label}(?:[ 	]*:[ 	]*|[ 	]+)([^\r\n]+)$",
                          text, flags=re.IGNORECASE | re.MULTILINE)
        matches = {hit.strip() for hit in hits if pattern.fullmatch(hit.strip())}
        values[field] = next(iter(matches)) if len(matches) == 1 else ""
    return values


def find_item(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) == 1 and IDENTIFIER.fullmatch(lines[0]):
        return lines[0]
    return ""


def purchase_order_on_header_row(document):
    # Use the label's position to recover values placed in a separate OCR text run.
    with closing(document[0]) as page, closing(page.get_textpage()) as text:
        width, height = page.get_size()
        left, top, right, bottom = HEADER_REGION
        row_width = right * width / 612
        candidates = set()
        with closing(text.search("Purchase Order", match_whole_word=False)) as search:
            while match := search.get_next():
                index, count = match
                x, y, _, ceiling = text.get_charbox(index)
                if not (left * width / 612 <= x < row_width
                        and height - bottom * height / 792 <= y <= height - top * height / 792):
                    continue
                label_end = text.get_charbox(index + count - 1)[2]
                padding = (ceiling - y) / 4
                value = text.get_text_bounded(label_end, y - padding, row_width,
                                              ceiling + padding).strip()
                value = value.lstrip(":").strip()
                if IDENTIFIER.fullmatch(value):
                    candidates.add(value)
    return next(iter(candidates)) if len(candidates) == 1 else ""


def read_barcodes(document, index, region):
    from PIL import ImageOps
    import zxingcpp

    image = render_region(document, index, region, scale=4)
    image = ImageOps.expand(image, border=16, fill=255)
    formats = zxingcpp.BarcodeFormat.AllLinear
    decoded = {code.text for code in zxingcpp.read_barcodes(image, formats=formats)}
    if not decoded:
        for threshold in (95, 150):
            contrast = image.point([0] * threshold + [255] * (256 - threshold))
            decoded.update(code.text for code in zxingcpp.read_barcodes(
                contrast, formats=formats, binarizer=zxingcpp.Binarizer.FixedThreshold,
            ))
    return decoded


def item_from_page(document, index, text):
    printed = find_item(text)
    decoded = read_barcodes(document, index, ITEM_BARCODE_REGION)
    if len(decoded) > 1 or (decoded and printed and printed not in decoded):
        return "", "Item text and barcode disagree, or multiple barcodes were found"
    if decoded:
        identifier = next(iter(decoded))
        if IDENTIFIER.fullmatch(identifier):
            return identifier, ""
    return printed, ""


def extract(path):
    notes = []
    with pdfium.PdfDocument(path) as document:
        (header, item), page_one_text = read_regions(document, 0, (HEADER_REGION, ITEM_REGION))
        values = header_values(header)
        if not values["purchase_order"]:
            values["purchase_order"] = purchase_order_on_header_row(document)
        if not values["purchase_order"]:
            codes = read_barcodes(document, 0, PO_BARCODE_REGION)
            if len(codes) == 1:
                value = next(iter(codes))
                if IDENTIFIER.fullmatch(value):
                    values["purchase_order"] = value
                    notes.append(PO_BARCODE_NOTE)
                else:
                    notes.append("Lower-right PO barcode is not a plain identifier")
            elif codes:
                notes.append("Multiple barcodes found in the lower-right PO area")
        values["item_number"], conflict = item_from_page(document, 0, item)
        if not page_one_text:
            notes.append("Page 1 has no searchable text")
        if not values["item_number"] and not conflict and len(document) > 1:
            (item,), page_two_text = read_regions(document, 1, (ITEM_REGION,))
            values["item_number"], conflict = item_from_page(document, 1, item)
            if values["item_number"]:
                notes.append("Item Number found on page 2")
            if not page_two_text and not values["item_number"]:
                notes.append("Page 2 has no searchable text")
        if conflict:
            notes.append(conflict)
    return values, notes


def letter_points(box):
    return tuple(edge * 72 for edge in box)


def router_text_regions(document):
    # Assign characters by their centers. A box that touches the next line
    # must not pick up that line just because the tops of its letters overlap.
    with closing(document[0]) as page, closing(page.get_textpage()) as text:
        width, height = page.get_size()
        matches = {field: [] for field in ROUTER_FIELDS}
        count = text.count_chars()
        for index in range(count):
            left, low, right, high = text.get_charbox(index)
            x = (left + right) / 2 / width * 8.5
            y = (height - (low + high) / 2) / height * 11
            for field, (x1, y1, x2, y2) in ROUTER_TEXT_BOXES.items():
                if x1 <= x <= x2 and y1 <= y <= y2:
                    matches[field].append(index)
        snippets = {}
        for field, indices in matches.items():
            parts = []
            end = -1
            for index in indices:
                if parts and index != end + 1:
                    parts.append(" ")
                parts.append(text.get_text_range(index, 1))
                end = index
            snippets[field] = "".join(parts)
        return snippets, count > 0


def extract_router(path):
    notes = []
    with pdfium.PdfDocument(path) as document:
        snippets, has_text = router_text_regions(document)
        values = {}
        for field, label in ROUTER_FIELDS.items():
            pattern = DATE if field == "release_date" else IDENTIFIER
            printed = " ".join(snippets[field].split())
            if not pattern.fullmatch(printed):
                printed = ""
            if field in ROUTER_BARCODE_BOXES:
                codes = read_barcodes(document, 0, letter_points(ROUTER_BARCODE_BOXES[field]))
                if len(codes) > 1 or (codes and printed and printed not in codes):
                    notes.append(f"{label}: printed text and barcode disagree, or multiple codes were found")
                    printed = ""
                elif not printed and len(codes) == 1:
                    decoded = next(iter(codes))
                    if pattern.fullmatch(decoded):
                        printed = decoded
                        notes.append(f"{label} read from barcode")
            values[field] = printed
        if not has_text:
            notes.append("Page 1 has no searchable text")
    return values, notes


def extract_shipper(path):
    regions = ((0, 0, 612, 792), *(letter_points(box) for box in (
        SHIPPER_HEADER_BOX, SHIPPER_ORDER_BOX, SHIPPER_PO_VALUE_BOX, SHIPPER_ORDER_VALUE_BOX,
    )))
    with pdfium.PdfDocument(path) as document:
        texts, has_text = read_regions(document, 0, regions)
    page_text, header_text, order_text, po_value, order_value = (
        "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())
        for text in texts
    )
    values = {}
    bare_label = re.compile("|".join(SHIPPER_LABELS.values()), flags=re.IGNORECASE)
    for field, label in SHIPPER_LABELS.items():
        box_text = order_text if field == "order_number" else header_text
        ending = r"(?: *[✓✔|])?" if field == "customer_po" else ""
        inline = re.compile(rf"^(?>{label})(?: *: *| +)({IDENTIFIER.pattern}){ending}$",
                            flags=re.IGNORECASE | re.MULTILINE)
        matches = set(inline.findall(box_text))
        stacked = re.findall(rf"^{label} *:?\n({IDENTIFIER.pattern})$", box_text,
                             flags=re.IGNORECASE | re.MULTILINE)
        matches.update(value for value in stacked if not bare_label.fullmatch(value))
        if field == "customer_po":
            numeric_po = re.fullmatch(rf":? *([0-9]+){ending}", po_value)
            if not matches and numeric_po:
                matches.add(numeric_po[1])
            if not matches:
                matches.update(inline.findall(page_text))
        else:
            matches.update(inline.findall(page_text))
        if field == "order_number":
            matches = {value for value in matches if re.search(r"[0-9]", value)}
            if IDENTIFIER.fullmatch(order_value) and re.search(r"[0-9]", order_value):
                matches = {order_value}
        values[field] = next(iter(matches)) if len(matches) == 1 else ""
    notes = [] if has_text else ["Page 1 has no searchable text. Enter the values from the preview."]
    return values, notes


def extract_call_sheet(path):
    with pdfium.PdfDocument(path) as document:
        (text,), has_text = read_regions(document, 0, (letter_points(CALL_NO_BOX),))
    call_no = re.sub(r"^Call\s+No(?:\.?\s*:\s*|\.?\s+|\.?$)", "", text.strip(),
                     flags=re.IGNORECASE)
    if len(call_no) <= 30 and IDENTIFIER.fullmatch(call_no):
        return {"call_no": call_no}, []
    note = ("Check the page 1 Call No preview" if has_text
            else "Page 1 has no searchable text. Enter the Call No from the preview.")
    return {"call_no": ""}, [note]


def render_region(document, index, region, scale):
    with closing(document[index]) as page:
        with closing(page.render(scale=scale)) as bitmap:
            image = bitmap.to_pil()
            left, top, right, bottom = region
            return image.crop((round(left * image.width / 612),
                               round(top * image.height / 792),
                               round(right * image.width / 612),
                               round(bottom * image.height / 792))).convert("L")


def scan_clip(document, index, region, label, grid=""):
    clip = render_region(document, index, region, scale=2.5)
    buffer = BytesIO()
    clip.save(buffer, format="JPEG", quality=88)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    controls = ('<label><input class="grid-toggle" type="checkbox"> '
                'Show measurements in inches</label>') if grid else ""
    return (f'<figure><figcaption>{label}</figcaption>{controls}<div class="measure"><img loading="lazy" '
            f'width="{clip.width}" height="{clip.height}" alt="{label}" '
            f'src="data:image/jpeg;base64,{encoded}">{grid}</div></figure>')


def po_measurement_grid():
    left, top, right, bottom = PO_PREVIEW
    width, height = right - left, bottom - top
    marks = []
    for x in range(0, width, 36):
        marks.append(f'<line x1="{x}" y1="0" x2="{x}" y2="{height}"/>'
                     f'<text x="{x + 3}" y="10">{(left + x) / 72:g}</text>')
    for y in range(0, height, 36):
        marks.append(f'<line x1="0" y1="{y}" x2="{width}" y2="{y}"/>'
                     f'<text x="3" y="{y + 21 if y == 0 else y + 9}">{(top + y) / 72:g}</text>')
    return (f'<svg viewBox="0 0 {width} {height}" preserveAspectRatio="none" '
            f'aria-hidden="true">{"".join(marks)}</svg>')


def write_review_card(report, path, values, notes, issue, fields, document_type, index):
    status = "Needs review" if issue or any(ends_in_dash(value) for value in values.values()) else "Extracted"
    filename = escape(path.name)
    report.write(f'<details data-file="{filename}"><summary>{filename} · '
                 f'<span class="record-status">{status}</span></summary>')
    if issue:
        report.write(f"<p>{escape(issue)}</p>")
    elif notes:
        report.write(f"<p>{escape('. '.join(notes))}</p>")
    report.write("<dl>")
    for field, label in fields.items():
        value = values.get(field)
        disabled = " disabled" if not value else ""
        warning_id = f"warning-{index}-{field}"
        report.write(
            f'<div><dt>{label}</dt><dd>'
            f'<input type="text" autocomplete="off" aria-label="{label}" data-field="{field}" '
            f'value="{escape(value or "")}" placeholder="Missing" aria-describedby="{warning_id}">'
            f'<button type="button" data-copy="{label}" aria-label="Copy {label}"{disabled}>'
            f'Copy</button><span class="field-warning" id="{warning_id}" hidden>'
            'Ends in a dash. Verify against the scan.</span></dd></div>'
        )
    report.write('</dl><p class="copy-status" role="status"></p><div class="clips">')
    try:
        with pdfium.PdfDocument(path) as document:
            if document_type == "routers-travelers":
                for box, label in ROUTER_PREVIEWS:
                    report.write(scan_clip(document, 0, letter_points(box), label))
            elif document_type == "shipper-worksheets":
                report.write(scan_clip(document, 0, letter_points(SHIPPER_HEADER_BOX),
                                       "Page 1 Packslip Number and Customer PO"))
                report.write(scan_clip(document, 0, letter_points(SHIPPER_ORDER_BOX), "Page 1 Order Number"))
            elif document_type == "call-sheets":
                report.write(scan_clip(document, 0, letter_points(CALL_NO_BOX), "Page 1 Call No"))
            else:
                report.write(scan_clip(document, 0, HEADER_REGION, "Page 1 header"))
                report.write(scan_clip(document, 0, ITEM_PREVIEW, "Page 1 item number area"))
                if not values.get("purchase_order"):
                    report.write(scan_clip(document, 0, PO_PREVIEW, "Page 1 lower-right PO area",
                                           grid=po_measurement_grid()))
                elif PO_BARCODE_NOTE in notes:
                    report.write(scan_clip(document, 0, PO_BARCODE_REGION, "Purchase Order barcode"))
                if len(document) > 1:
                    if not values.get("item_number") or any("page 2" in note.lower() for note in notes):
                        report.write(scan_clip(document, 1, ITEM_PREVIEW, "Page 2 item number area"))
    except (OSError, ValueError, RuntimeError, pdfium.PdfiumError):
        report.write("<p>Some scan clips could not be displayed.</p>")
    report.write("</div></details>\n")


def ends_in_dash(value):
    return value.rstrip().endswith(tuple(TRAILING_DASHES))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_folder", type=Path)
    parser.add_argument("output_html", type=Path)
    profiles = {
        "receivers": (FIELD_LABELS, extract, "Receiver verification"),
        "routers-travelers": (ROUTER_FIELDS, extract_router, "Routers–Travelers verification"),
        "shipper-worksheets": (SHIPPER_FIELDS, extract_shipper, "Shipper-Worksheets verification"),
        "call-sheets": (CALL_FIELDS, extract_call_sheet, "Call Sheet verification"),
    }
    parser.add_argument("--document-type", choices=profiles, default="receivers")
    args = parser.parse_args()
    fields, read_record, title = profiles[args.document_type]
    if not args.input_folder.is_dir():
        parser.error("The input folder does not exist.")
    if args.output_html.suffix.lower() != ".html" or args.output_html.exists():
        parser.error("Choose a new .html filename for the verification report.")
    try:
        import PIL
        import zxingcpp
    except ImportError:
        parser.error("Install Pillow and zxing-cpp to generate clips and read barcodes.")
    paths = batch_pdfs(args.input_folder)
    if not paths:
        parser.error("The input folder contains no PDFs.")
    total = len(paths)
    interactive = sys.stderr.isatty()
    print(f"Preparing {total:,} PDFs…", file=sys.stderr, flush=True)
    fingerprint = content_fingerprint(paths, args.document_type)
    complete = 0
    with args.output_html.open("x", encoding="utf-8") as report:
        report.write(REPORT_START.replace("__COPY_HASH__", COPY_SCRIPT_HASH)
                     .replace("__REPORT_TITLE__", title)
                     .replace("__PDF_COUNT__", f"{total:,}")
                     .replace("__BATCH_FOLDER__", escape(str(args.input_folder.resolve()))))
        save_name = escape(args.output_html.stem + "_review.json")
        report.write(f'<section id="review-controls" class="review-controls" data-batch-format="content-v1" '
                     f'data-batch="{fingerprint}" data-save-name="{save_name}">'
                     '<button type="button" id="save-review">Save review</button> '
                     '<label>Load saved review <input type="file" id="load-review" accept=".json"></label>'
                     '<p id="review-status" role="status">Save before closing to keep corrections.</p>'
                     '</section>')
        for index, path in enumerate(paths, 1):
            if interactive or index == 1 or index == total or index % 25 == 0:
                prefix = "\r" if interactive else ""
                print(f"{prefix}Processing PDF {index:,} of {total:,}…",
                      end="" if interactive else "\n", file=sys.stderr, flush=True)
            values = {}
            notes = []
            issue = ""
            try:
                values, notes = read_record(path)
            except (OSError, ValueError, RuntimeError, pdfium.PdfiumError) as error:
                issue = f"Could not read PDF ({type(error).__name__})"
            else:
                missing = [field for field in fields if not values[field]]
                if missing:
                    issue = ". ".join(["Missing or unreadable " + ", ".join(fields[field] for field in missing), *notes])
            if not issue and not any(ends_in_dash(value) for value in values.values()):
                complete += 1
            write_review_card(report, path, values, notes, issue, fields, args.document_type, index)
        report.write(f"</main><script>{COPY_SCRIPT}</script></html>")
    if interactive:
        print(file=sys.stderr)
    print(f"{complete:,} complete, {total - complete:,} to review.", file=sys.stderr)


if __name__ == "__main__":
    main()
