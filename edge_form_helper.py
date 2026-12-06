"""Fill reviewed document records in Edge for manual check-in."""

import argparse
import json
from html.parser import HTMLParser
from pathlib import Path, PureWindowsPath
from urllib.parse import parse_qs, urlencode, urlsplit

EDGE_DEBUG_ENDPOINT = "http://127.0.0.1:9222"
PORTAL_HOST = "dm.tcc.etn.com"
CHECK_IN_URL = f"https://{PORTAL_HOST}/urm/idcplg?" + urlencode({
    "IdcService": "CHECKIN_NEW_FORM",
    "dpTriggerValue": "AeroWARRI",
    "dpDisplayLabel": "Aerospace - East Providence, RI",
})
TYPE = "Manufacturing Records"
SUBTYPE = "Routers-Travelers"
FIELDS = {
    "item_number": ("Part Number", "xLongText1"),
    "id": ("ID Number", "xLongText12"),
    "work_order": ("WO Number", "xLongText13"),
    "release_date": ("Release Date", "xDate4"),
}
PROFILES = {
    "routers-travelers": (TYPE, SUBTYPE, FIELDS, "Routers–Travelers verification"),
    "receivers": ("Receiving & Inspection Documents", "Receivers", {
        "item_number": ("Part Number", "xLongText1"),
        "purchase_order": ("Purchase Order", "xLongText8"),
        "receipt_date": ("Receipt Date", "xDate6"),
        "receiver": ("Receiver Number", "xText7"),
    }, "Receiver verification"),
    "shipper-worksheets": ("Packing Slips", "Shipper-Worksheets", {
        "packslip_number": ("Packslip Number", "xLongText10"),
        "customer_po": ("Customer PO", "xText13"),
        "order_number": ("Order Number", "xText14"),
    }, "Shipper-Worksheets verification"),
}
TYPE_SELECTOR = 'select[name="xRM_RecordType"]:visible'
SUBTYPE_SELECTOR = 'select[name="xMemo1"]:visible'


def report_batch_folder(report):
    """Return the original folder if the report recorded it and it still exists."""
    class BatchMetadata(HTMLParser):
        path = ""

        def handle_starttag(self, tag, attrs):
            attributes = dict(attrs)
            if tag == "meta" and attributes.get("name") == "scanning-batch-folder":
                self.path = attributes.get("content", "")

    parser = BatchMetadata()
    try:
        with report.open(encoding="utf-8-sig") as stream:
            parser.feed(stream.read(8192))
        if parser.path:
            folder = Path(parser.path)
            if folder.is_absolute() and folder.is_dir():
                return folder
    except (OSError, UnicodeError, ValueError):
        pass
    return None


def ready_records(path):
    saved = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(saved, dict) or saved.get("version") != 1 or not isinstance(saved.get("review"), list):
        raise ValueError("Choose the JSON file downloaded by Save review.")
    ready = []
    for record in saved["review"]:
        if not isinstance(record, dict) or record.get("ready") is not True:
            continue
        name, values = record.get("file"), record.get("values")
        if not isinstance(name, str) or not name.lower().endswith(".pdf"):
            continue
        if isinstance(values, dict) and all(
            isinstance(values.get(field), str) and values[field].strip()
            for field in FIELDS
        ):
            ready.append((name, {field: values[field].strip() for field in FIELDS}))
    if not ready:
        raise ValueError("No complete Routers–Travelers records are marked Ready for entry.")
    return ready


def on_check_in(url):
    parts = urlsplit(url)
    return (
        parts.scheme == "https" and parts.netloc.lower() == PORTAL_HOST
        and parts.path == "/urm/idcplg"
        and parse_qs(parts.query).get("IdcService") == ["CHECKIN_NEW_FORM"]
    )


def locate_form(context):
    candidates = []
    for page in context.pages:
        for frame in page.frames:
            if on_check_in(frame.url) and frame.locator(TYPE_SELECTOR).count() == 1:
                candidates.append((page, frame))
    if len(candidates) != 1:
        raise ValueError("Open exactly one blank New Check-in form in the connected Edge window.")
    return candidates[0]


def fill_form(frame, values, expect, profile=PROFILES["routers-travelers"]):
    expected_type, expected_subtype, fields, _ = profile
    document_type = frame.locator(TYPE_SELECTOR)
    subtype = frame.locator(SUBTYPE_SELECTOR)
    if document_type.input_value() not in ("", expected_type):
        raise ValueError(f"Start from a blank check-in form, or select {expected_type}.")
    if subtype.input_value() not in ("", expected_subtype):
        raise ValueError(f"Start from a blank check-in form, or select {expected_subtype}.")
    if document_type.input_value() != expected_type:
        document_type.select_option(value=expected_type)
    if subtype.input_value() != expected_subtype:
        subtype.select_option(value=expected_subtype)
    expect(document_type).to_have_value(expected_type)
    expect(subtype).to_have_value(expected_subtype)

    controls = []
    for field, (label, name) in fields.items():
        control = frame.locator(f'input[type="text"][name="{name}"]:visible')
        expect(control).to_be_editable()
        if control.input_value() not in ("", values[field]):
            raise ValueError(f"{label} already contains another value. Open a blank form.")
        controls.append((control, values[field]))

    for control, value in controls:
        if control.input_value() != value:
            control.fill(value)
            control.blur()
    for control, value in controls:
        expect(control).to_have_value(value)


def matching_pdf(folder, filename):
    if (Path(filename).name != filename or PureWindowsPath(filename).name != filename
            or not filename.lower().endswith(".pdf")):
        raise ValueError("The saved record does not contain a valid PDF filename.")
    folder = folder.resolve(strict=True)
    path = (folder / filename).resolve(strict=True)
    if path.parent != folder or path.name != filename or not path.is_file():
        raise ValueError("The matching PDF is not directly in the selected batch folder.")
    return path


def select_pdf(frame, path):
    if not on_check_in(frame.url):
        raise ValueError("Return to New Check-in before selecting the PDF.")
    control = frame.locator('input[type="file"][name="primaryFile"]:visible')
    control.wait_for(state="visible")
    if control.evaluate("input => input.files.length"):
        raise ValueError("Primary File already has a selection. Clear it or use a blank form.")
    control.set_input_files(str(path))
    selected = control.evaluate("input => Array.from(input.files, file => file.name)")
    if selected != [path.name]:
        raise ValueError("The Primary File selection could not be verified.")


REVIEW_CONTROLS = """() => {
    let filling = false;
    const banner = document.createElement("p");
    banner.textContent = "Edge connected. Open a blank New Check-in form before filling each record.";
    document.querySelector("#review-controls").before(banner);
    for (const record of document.querySelectorAll("details[data-file]")) {
        const ready = record.querySelector(".ready");
        const status = record.querySelector(".copy-status");
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = "Fill in Edge";
        button.style.margin = "0 0 0.5rem";
        status.before(button);
        button.addEventListener("click", async () => {
            if (filling) return;
            if (!ready.checked) {
                status.textContent = "Verify the values and mark Ready for entry first.";
                return;
            }
            const values = Object.fromEntries(
                [...record.querySelectorAll("input[data-field]")]
                    .map(input => [input.dataset.field, input.value.trim()])
            );
            filling = true;
            button.disabled = true;
            status.textContent = "Filling the portal form…";
            try {
                const response = await window.fillReviewedRouter(record.dataset.file, values);
                status.textContent = response.message;
            } catch {
                status.textContent = "The Edge helper disconnected. Start it again to resume.";
            } finally {
                button.disabled = false;
                filling = false;
            }
        });
    }
}"""


def run_review_tab(context, report_path, pdf_folder, expect, playwright_error, document_type="routers-travelers"):
    profile = PROFILES[document_type]
    fields = profile[2]
    try:
        from document_extract import batch_fingerprint
    except ImportError as error:
        raise ValueError("Keep document_extract.py beside this script and use the extraction environment.") from error

    pdf_folder = pdf_folder.resolve(strict=True)
    if not pdf_folder.is_dir():
        raise ValueError("Choose the original PDF batch folder.")
    pdfs = sorted(path for path in pdf_folder.iterdir()
                  if path.is_file() and path.suffix.lower() == ".pdf")
    expected_batch = batch_fingerprint(pdf_folder, pdfs, document_type)
    report_tab = context.new_page()
    report_tab.goto(report_path.resolve(strict=True).as_uri(), wait_until="domcontentloaded")
    report_url = report_tab.url
    controls = report_tab.locator("#review-controls")
    if (urlsplit(report_url).scheme != "file" or controls.count() != 1
            or controls.get_attribute("data-batch") != expected_batch
            or report_tab.title() != profile[3]):
        raise ValueError("The report and PDF folder do not match. Use the original, unchanged batch folder.")
    names = set(report_tab.locator("details[data-file]").evaluate_all(
        "records => records.map(record => record.dataset.file)"
    ))

    def fill_reviewed(source, filename, values):
        if (source["page"] != report_tab or source["frame"] != report_tab.main_frame
                or source["frame"].url != report_url):
            return {"message": "Open the original review report to fill a record."}
        if (not isinstance(filename, str) or filename not in names or not isinstance(values, dict)
                or any(not isinstance(values.get(field), str) or not values[field].strip()
                       for field in fields)):
            return {"message": "Review the record and provide all required values before filling."}
        values = {field: values[field].strip() for field in fields}
        try:
            pdf = matching_pdf(pdf_folder, filename)
            portal, frame = locate_form(context)
            file_input = frame.locator('input[type="file"][name="primaryFile"]:visible')
            file_input.wait_for(state="visible")
            if file_input.evaluate("input => input.files.length"):
                raise ValueError("Primary File already has a selection. Open a fresh check-in form.")
            fill_form(frame, values, expect, profile)
            select_pdf(frame, pdf)
            portal.bring_to_front()
        except (OSError, ValueError, playwright_error, AssertionError) as error:
            message = str(error).splitlines()
            return {"message": f"Fill stopped. {message[0] if message else 'Check the portal form.'}"}
        return {"message": "Form filled and PDF selected. Verify the portal form and click Check In there."}

    report_tab.expose_binding("fillReviewedRouter", fill_reviewed)
    report_tab.evaluate(REVIEW_CONTROLS)
    report_tab.bring_to_front()
    print("Review tab is ready. Close it to stop the helper.")
    report_tab.wait_for_event("close", timeout=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review_file", type=Path, help="Saved review JSON, or the HTML report with --review-tab")
    parser.add_argument("--review-tab", action="store_true", help="Add Fill in Edge buttons to the HTML report")
    parser.add_argument("--pdf-folder", type=Path, help="Select the matching PDF from this batch folder")
    attach_mode = parser.add_mutually_exclusive_group()
    attach_mode.add_argument("--attach", action="store_true",
                        help="Use a signed-in Edge window with local debugging enabled on port 9222")
    attach_mode.add_argument("--attach-work-profile", action="store_true",
                             help="Use the default Edge profile enabled through edge://inspect")
    parser.add_argument("--document-type", choices=PROFILES, default="routers-travelers")
    args = parser.parse_args()
    if not args.review_tab and args.document_type != "routers-travelers":
        parser.error("Use the review tab for this document type.")
    attach_existing = args.attach or args.attach_work_profile
    if args.review_tab:
        if not args.attach_work_profile:
            parser.error("--review-tab requires --attach-work-profile.")
        if args.review_file.suffix.lower() != ".html" or not args.review_file.is_file():
            parser.error("Choose the existing HTML report for --review-tab.")
        if args.pdf_folder is None:
            args.pdf_folder = report_batch_folder(args.review_file)
        if args.pdf_folder is None:
            parser.error("The report has no accessible batch folder. Choose it in the scanning menu or use --pdf-folder.")
    else:
        try:
            records = ready_records(args.review_file)
        except (OSError, ValueError) as error:
            parser.error(str(error))

        for index, (name, _) in enumerate(records, 1):
            print(f"{index}. {name!r}")
        try:
            selected = int(input("Select the record number (0 to exit): ").strip())
        except ValueError:
            parser.error("Enter a record number from the list.")
        if selected == 0:
            return
        if not 1 <= selected <= len(records):
            parser.error("Enter a record number from the list.")
        name, values = records[selected - 1]
        pdf = None
        if args.pdf_folder is not None:
            try:
                pdf = matching_pdf(args.pdf_folder, name)
            except (OSError, ValueError) as error:
                parser.error(f"Could not find the matching PDF for {name!r}: {error}")

    try:
        from playwright.sync_api import Error, expect, sync_playwright
    except ImportError:
        parser.error("Install Playwright with: python -m pip install playwright")

    try:
        with sync_playwright() as playwright:
            if attach_existing:
                try:
                    endpoint = "msedge" if args.attach_work_profile else EDGE_DEBUG_ENDPOINT
                    if args.attach_work_profile:
                        print("If Edge asks whether to allow the debugging connection, approve it in Edge.")
                    browser = playwright.chromium.connect_over_cdp(endpoint, timeout=30000)
                except Error:
                    if args.attach_work_profile:
                        parser.exit(1, "Could not connect to the default Edge profile. Check edge://inspect, "
                                       "your Playwright version, and workplace policy.\n")
                    parser.exit(1, "Could not connect to local Edge on port 9222. "
                                   "Check that Edge was started with local debugging and IT policy allows it.\n")
                if len(browser.contexts) != 1:
                    parser.exit(1, "Could not identify one Edge browser context. Use one work profile for this pilot.\n")
                context = browser.contexts[0]
            else:
                browser = playwright.chromium.launch(channel="msedge", headless=False)
                context = browser.new_context(no_viewport=True)
                page = context.new_page()
                try:
                    page.goto(CHECK_IN_URL, wait_until="domcontentloaded", timeout=20000)
                except Error:
                    print("Navigate to New Check-in in the Edge window if it did not open.")
            context.set_default_timeout(10000)
            if args.review_tab:
                try:
                    run_review_tab(context, args.review_file, args.pdf_folder, expect, Error, args.document_type)
                except (OSError, ValueError) as error:
                    parser.exit(1, f"{error}\n")
                return
            input("Open one blank New Check-in form in Edge, then press Enter here. ")
            try:
                target, frame = locate_form(context)
                target.bring_to_front()
                fill_form(frame, values, expect)
                if pdf is not None:
                    select_pdf(frame, pdf)
            except (Error, ValueError, AssertionError) as error:
                message = str(error).splitlines()
                print(f"Fill stopped. Check the form before continuing. {message[0] if message else ''}")
            else:
                file_status = "PDF selected." if pdf is not None else "Choose the matching PDF manually."
                print(f"Filled the form for {name!r}. {file_status} Verify the form and Check In manually.")
            if attach_existing:
                print("The pilot has disconnected. Your Edge window stays open.")
            else:
                input("Leave this prompt open while reviewing the form. Press Enter to close the pilot window. ")
    except Error:
        parser.exit(1, "Playwright could not open or control Edge. Check that Edge is installed and available for automation.\n")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print()
