"""Create a local HTML verification report from searchable Receiver PDFs."""

import argparse
import base64
import re
import sys
from contextlib import closing
from html import escape
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium

HEADER_REGION = (385, 39, 610, 144)
ITEM_REGION = (125, 615, 315, 665)
ITEM_PREVIEW = (25, 565, 330, 680)

REPORT_START = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>Receiver verification</title>
<style>
body { font: 16px system-ui, sans-serif; margin: 2rem auto; max-width: 64rem; padding: 0 1rem; color: #182433; background: #f6f8fa; }
details { background: white; border: 1px solid #d9e0e8; border-radius: 8px; margin: .6rem 0; padding: .8rem 1rem; }
summary { cursor: pointer; font-weight: 600; overflow-wrap: anywhere; }
dl { display: grid; grid-template-columns: repeat(auto-fit,minmax(10rem,1fr)); gap: .7rem; }
dt, figcaption { color: #42536a; font-size: .9rem; }
dd { margin: .2rem 0; font-weight: 600; }
.clips { display: flex; flex-wrap: wrap; gap: 1rem; }
figure { margin: 0; }
img { display: block; max-width: 100%; height: auto; border: 1px solid #d9e0e8; }
</style>
<main><h1>Receiver verification</h1>
<p>Expand a filename to compare the extracted values with the scan.</p>
"""

FIELDS = ("receiver", "receipt_date", "purchase_order", "item_number")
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


def extract(path):
    notes = []
    with pdfium.PdfDocument(path) as document:
        (header, item), page_one_text = read_regions(document, 0, (HEADER_REGION, ITEM_REGION))
        values = header_values(header)
        values["item_number"] = find_item(item)
        if not page_one_text:
            notes.append("Page 1 has no searchable text")
        if not values["item_number"] and len(document) > 1:
            (item,), page_two_text = read_regions(document, 1, (ITEM_REGION,))
            values["item_number"] = find_item(item)
            if not page_two_text:
                notes.append("Page 2 has no searchable text")
    return values, notes


def scan_clip(document, index, region, label):
    with closing(document[index]) as page:
        with closing(page.render(scale=2.5)) as bitmap:
            image = bitmap.to_pil()
            left, top, right, bottom = region
            clip = image.crop((round(left * image.width / 612),
                               round(top * image.height / 792),
                               round(right * image.width / 612),
                               round(bottom * image.height / 792))).convert("L")
    buffer = BytesIO()
    clip.save(buffer, format="JPEG", quality=88)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return (f'<figure><figcaption>{label}</figcaption><img loading="lazy" '
            f'width="{clip.width}" height="{clip.height}" alt="{label}" '
            f'src="data:image/jpeg;base64,{encoded}"></figure>')


def write_review_card(report, path, values, issue):
    status = "Needs review" if issue else "Extracted"
    report.write(f"<details><summary>{escape(path.name)} · {status}</summary>")
    if issue:
        report.write(f"<p>{escape(issue)}</p>")
    labels = ("Receiver Number", "Receipt Date", "Purchase Order", "Item Number")
    report.write("<dl>")
    for field, label in zip(FIELDS, labels):
        report.write(f"<div><dt>{label}</dt><dd>{escape(values.get(field) or 'Missing')}</dd></div>")
    report.write('</dl><div class="clips">')
    try:
        with pdfium.PdfDocument(path) as document:
            report.write(scan_clip(document, 0, HEADER_REGION, "Page 1 header"))
            report.write(scan_clip(document, 0, ITEM_PREVIEW, "Page 1 item number area"))
            if len(document) > 1:
                (item,), _ = read_regions(document, 0, (ITEM_REGION,))
                if not find_item(item):
                    report.write(scan_clip(document, 1, ITEM_PREVIEW, "Page 2 item number area"))
    except (OSError, ValueError, RuntimeError, pdfium.PdfiumError):
        report.write("<p>Some scan clips could not be displayed.</p>")
    report.write("</div></details>\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_folder", type=Path)
    parser.add_argument("output_html", type=Path)
    args = parser.parse_args()
    if not args.input_folder.is_dir():
        parser.error("The input folder does not exist.")
    if args.output_html.suffix.lower() != ".html" or args.output_html.exists():
        parser.error("Choose a new .html filename for the verification report.")
    try:
        import PIL
    except ImportError:
        parser.error("Install Pillow to generate scan clips.")
    paths = sorted(path for path in args.input_folder.iterdir()
                   if path.is_file() and path.suffix.lower() == ".pdf")
    if not paths:
        parser.error("The input folder contains no PDFs.")
    complete = 0
    with args.output_html.open("x", encoding="utf-8") as report:
        report.write(REPORT_START)
        report.write(f"<p>{len(paths):,} PDFs in this report.</p>")
        for path in paths:
            values = {}
            issue = ""
            try:
                values, notes = extract(path)
            except (OSError, ValueError, RuntimeError, pdfium.PdfiumError) as error:
                issue = f"Could not read PDF ({type(error).__name__})"
            else:
                missing = [field for field in FIELDS if not values[field]]
                if missing:
                    issue = ". ".join(["Missing or unreadable " + ", ".join(missing), *notes])
            if not issue:
                complete += 1
            write_review_card(report, path, values, issue)
        report.write("</main></html>")
    print(f"{complete} complete, {len(paths) - complete} to review.", file=sys.stderr)


if __name__ == "__main__":
    main()
