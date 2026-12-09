"""Generate a local, interactive measurement sheet for page 1 of a PDF."""

import argparse
import base64
from contextlib import closing
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium

HTML = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; script-src 'unsafe-inline'; style-src 'unsafe-inline'">
<title>Measure PDF fields</title>
<style>
body { margin: 2rem auto; padding: 0 1rem; max-width: 1080px; font: 16px system-ui; background: #f4f6f9; color: #182433; }
.layout { display: grid; grid-template-columns: minmax(0, 2fr) minmax(15rem, 1fr); gap: 1rem; align-items: start; }
aside { background: white; padding: 1rem; border-radius: .5rem; position: sticky; top: 1rem; }
label, textarea { display: block; margin: .6rem 0; }
input, textarea { width: 100%; box-sizing: border-box; font: inherit; }
button { font: inherit; padding: .35rem .6rem; }
canvas { display: block; width: 100%; background: white; cursor: crosshair; touch-action: none; }
@media(max-width: 700px) { .layout { grid-template-columns: 1fr; } aside { position: static; } }
</style>
<h1>Measure PDF fields</h1>
<p>Page 1. Enter a label, then drag a box around the printed value or the full barcode. Include a little blank space around the barcode. Draw another box to add another measurement.</p>
<div class="layout">
<canvas id="page" data-width="__WIDTH__" data-height="__HEIGHT__" aria-label="Page 1, draw field boxes here"></canvas>
<aside>
<label>Field or barcode <input id="name" list="fields" placeholder="Choose or type a label"></label>
<datalist id="fields"><option>Work Order</option><option>ID</option><option>Item Number</option><option>Release Date</option><option>Packslip</option><option>Cust. PO</option><option>Order</option></datalist>
<p>Distances are in inches from the left and top page edges.</p>
<label>Measurements <textarea id="result" rows="10" readonly></textarea></label>
<button id="copy" type="button">Copy measurements</button>
<button id="undo" type="button">Undo last box</button>
<p id="status" role="status"></p>
</aside>
</div>
<script>
const canvas = document.querySelector("#page");
const field = document.querySelector("#name");
const result = document.querySelector("#result");
const status = document.querySelector("#status");
const context = canvas.getContext("2d");
const boxes = [];
const image = new Image();
let start;
let current;
let activePointer;
function coords(event) {
    const rect = canvas.getBoundingClientRect();
    return {
        x: Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
        y: Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))
    };
}
function boxFor(a, b) {
    return {
        x: Math.min(a.x, b.x), y: Math.min(a.y, b.y),
        right: Math.max(a.x, b.x), bottom: Math.max(a.y, b.y)
    };
}
function redraw() {
    context.drawImage(image, 0, 0);
    context.strokeStyle = "#006bb3";
    context.fillStyle = "rgba(0, 107, 179, .12)";
    context.lineWidth = 3;
    const visible = start && current ? [...boxes, boxFor(start, current)] : boxes;
    for (const box of visible) {
        const rect = [box.x * canvas.width, box.y * canvas.height,
            (box.right - box.x) * canvas.width, (box.bottom - box.y) * canvas.height];
        context.fillRect(...rect);
        context.strokeRect(...rect);
    }
}
function update() {
    const w = Number(canvas.dataset.width) / 72;
    const h = Number(canvas.dataset.height) / 72;
    const inches = n => n.toFixed(2);
    const lines = boxes.map(b =>
        `${b.name}: left ${inches(b.x*w)}, top ${inches(b.y*h)}, right ${inches(b.right*w)}, bottom ${inches(b.bottom*h)}`);
    result.value = [`Page 1 (${inches(w)} by ${inches(h)} inches)`, ...lines].join("\\n");
    redraw();
}
image.onload = () => {
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    update();
};
image.src = "data:image/png;base64,__IMAGE__";
canvas.addEventListener("pointerdown", event => {
    if (!image.complete || activePointer !== undefined || event.button !== 0) return;
    if (!field.value.trim()) {
        status.textContent = "Enter a field label before drawing.";
        field.focus();
        return;
    }
    activePointer = event.pointerId;
    start = current = coords(event);
    canvas.setPointerCapture(activePointer);
});
canvas.addEventListener("pointermove", event => {
    if (event.pointerId !== activePointer) return;
    current = coords(event);
    redraw();
});
canvas.addEventListener("pointerup", event => {
    if (event.pointerId !== activePointer) return;
    const box = boxFor(start, coords(event));
    start = current = activePointer = undefined;
    if (box.right > box.x && box.bottom > box.y) {
        boxes.push({...box, name: field.value.trim()});
        status.textContent = "Measurement added.";
    }
    update();
});
canvas.addEventListener("pointercancel", event => {
    if (event.pointerId !== activePointer) return;
    start = current = activePointer = undefined;
    redraw();
});
document.querySelector("#undo").onclick = () => {
    boxes.pop();
    update();
};
document.querySelector("#copy").onclick = async () => {
    try {
        await navigator.clipboard.writeText(result.value);
        status.textContent = "Measurements copied.";
    } catch {
        result.focus();
        result.select();
        status.textContent = "Press Ctrl+C to copy the selected measurements.";
    }
};
</script>
</html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("output_html", type=Path)
    args = parser.parse_args()
    if args.output_html.suffix.lower() != ".html" or args.output_html.exists():
        parser.error("Choose a new .html filename.")
    try:
        with pdfium.PdfDocument(args.pdf) as document, closing(document[0]) as page:
            width, height = page.get_size()
            with closing(page.render(scale=1.75)) as bitmap:
                content = BytesIO()
                bitmap.to_pil().save(content, format="PNG")
        encoded = base64.b64encode(content.getvalue()).decode("ascii")
        html = HTML.replace("__WIDTH__", str(width)).replace("__HEIGHT__", str(height))
        with args.output_html.open("x", encoding="utf-8") as report:
            report.write(html.replace("__IMAGE__", encoded))
    except (OSError, ValueError, IndexError, ImportError, pdfium.PdfiumError) as error:
        parser.error(f"Could not create the measurement sheet: {error}")


if __name__ == "__main__":
    main()
