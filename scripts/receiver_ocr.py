"""Extract four fields from local receiver PDFs using PDFium and Tesseract."""

import argparse
import csv
import re
import shutil
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium
from PIL import ImageOps

FIELDS = ("receiver", "receipt_date", "purchase_order", "item_number")
LABELS = {
    "receiver": r"Receiver",
    "receipt_date": r"Receipt\s+Date",
    "purchase_order": r"Purchase\s+Order",
}
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
DATE = re.compile(r"(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}[-/]\d{1,2}[-/]\d{1,2})")


def render(document, index):
    page = document[index]
    try:
        bitmap = page.render(scale=300 / 72)
        try:
            return bitmap.to_pil().convert("L")
        finally:
            bitmap.close()
    finally:
        page.close()


def recognize(image, box, executable, mode):
    # The boxes use points on the Letter overlay and scale with the scan.
    left, top, right, bottom = box
    crop = image.crop((round(left * image.width / 612),
                       round(top * image.height / 792),
                       round(right * image.width / 612),
                       round(bottom * image.height / 792)))
    crop = ImageOps.expand(crop, border=20, fill=255)
    encoded = BytesIO()
    crop.save(encoded, format="PNG")
    process = subprocess.run(
        [executable, "stdin", "stdout", "-l", "eng", "--dpi", "300", "--psm", str(mode)],
        input=encoded.getvalue(), capture_output=True, check=True, timeout=60,
    )
    return process.stdout.decode("utf-8").strip()


def header_values(text):
    values = {}
    for field, label in LABELS.items():
        pattern = DATE if field == "receipt_date" else IDENTIFIER
        inline_label = label.replace(r"\s+", r"[ 	]+")
        hits = re.findall(rf"^[ 	]*{inline_label}(?:[ 	]*:[ 	]*|[ 	]+)([^\r\n]+)$",
                          text, flags=re.IGNORECASE | re.MULTILINE)
        matches = {hit.strip() for hit in hits if pattern.fullmatch(hit.strip())}
        values[field] = next(iter(matches)) if len(matches) == 1 else ""
    return values


def find_item(image, executable):
    # Read the human-readable value below the barcode. Keep the crop to
    # the right of the label and below the estimated bar area.
    text = recognize(image, (125, 615, 315, 665), executable, 11)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) == 1 and IDENTIFIER.fullmatch(lines[0]):
        return lines[0]
    return ""


def extract(path, executable):
    with pdfium.PdfDocument(path) as document:
        first = render(document, 0)
        values = header_values(recognize(first, (385, 39, 610, 144), executable, 6))
        values["item_number"] = find_item(first, executable)
        if not values["item_number"] and len(document) > 1:
            values["item_number"] = find_item(render(document, 1), executable)
        return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_folder", type=Path)
    parser.add_argument("output_csv", type=Path)
    parser.add_argument("--tesseract", default="tesseract", help="Path to the Tesseract executable")
    args = parser.parse_args()
    executable = shutil.which(args.tesseract)
    if not executable:
        parser.error("Tesseract was not found. Use --tesseract with the full executable path.")
    if not args.input_folder.is_dir():
        parser.error("The input folder does not exist.")
    if args.output_csv.suffix.lower() != ".csv":
        parser.error("The output filename must end in .csv.")
    paths = sorted(path for path in args.input_folder.iterdir()
                   if path.is_file() and path.suffix.lower() == ".pdf")
    if not paths:
        parser.error("The input folder contains no PDFs.")
    review = args.output_csv.with_name(args.output_csv.stem + "_review.csv")
    if args.output_csv.exists() or review.exists():
        parser.error("An output file already exists. Choose a new output filename.")

    with args.output_csv.open("x", encoding="utf-8-sig", newline="") as output, \
            review.open("x", encoding="utf-8-sig", newline="") as review_file:
        extracted = csv.DictWriter(output, fieldnames=("source_file", *FIELDS))
        flagged = csv.writer(review_file)
        extracted.writeheader()
        flagged.writerow(("source_file", "issue", *FIELDS))
        complete = 0
        for path in paths:
            try:
                values = extract(path, executable)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                flagged.writerow((path.name, type(error).__name__))
                continue
            missing = [field for field in FIELDS if not values[field]]
            if missing:
                flagged.writerow((path.name, "Missing or unreadable " + ", ".join(missing),
                                  *(values[field] for field in FIELDS)))
            else:
                extracted.writerow({"source_file": path.name, **values})
                complete += 1
    print(f"{complete} complete, {len(paths) - complete} to review.", file=sys.stderr)


if __name__ == "__main__":
    main()
