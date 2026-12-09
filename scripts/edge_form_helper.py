"""Fill reviewed document records in Edge for manual check-in."""

import argparse
import json
import re
from tempfile import NamedTemporaryFile
from pathlib import Path, PureWindowsPath
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from review_batch import ReportMetadata, matches_batch

EDGE_DEBUG_ENDPOINT = "http://127.0.0.1:9222"
PORTAL_HOST = "dm.tcc.etn.com"
CHECK_IN_PROFILE = "Aerospace"
CHECK_IN_TRIGGER = "AeroWARRI"
CHECK_IN_URL = f"https://{PORTAL_HOST}/urm/idcplg?" + urlencode({
    "IdcService": "CHECKIN_NEW_FORM",
    "dpTriggerValue": CHECK_IN_TRIGGER,
    "dpDisplayLabel": CHECK_IN_PROFILE,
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
    "call-sheets": (TYPE, "Call Sheet", {
        "call_no": ("Call No", "xText17"),
    }, "Call Sheet verification"),
}
TYPE_SELECTOR = 'select[name="xRM_RecordType"]:visible'
SUBTYPE_SELECTOR = 'select[name="xMemo1"]:visible'
PRIMARY_FILE_SELECTOR = 'input[type="file"][name="primaryFile"]:visible'
CHECK_IN_BUTTON = re.compile(r"^check[ -]+in$", re.IGNORECASE)


def select_review_batch(report_path, folder, document_type, choose_folder=None):
    report = ReportMetadata(report_path)
    supported = {profile[3]: kind for kind, profile in PROFILES.items()}
    detected = supported.get(report.title)
    if detected is None or not re.fullmatch(r"[a-f0-9]{64}", report.fingerprint):
        raise ValueError("Choose an HTML review report created by the scanning extractor.")
    if document_type is not None and document_type != detected:
        raise ValueError(f"This report is for {detected}. Choose that document type or use Check In Scans.")
    if report.fingerprint_format not in ("", "content-v1"):
        raise ValueError("This report format is newer than the helper. Update the scanning tools.")
    folder = folder if folder is not None else report.folder
    while True:
        try:
            if matches_batch(report, folder, detected):
                return folder.resolve(), detected, report.fingerprint
        except OSError as error:
            if choose_folder is None:
                raise ValueError("Could not read the PDF batch folder.") from error
        message = "The PDF batch could not be located or does not match this report."
        if choose_folder is None:
            raise ValueError(message)
        print(message)
        folder = choose_folder()
        if folder is None:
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


def on_portal(url):
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.netloc.lower() == PORTAL_HOST
            and parts.path.lower().startswith("/urm/"))


def check_in_form(frame):
    if not on_portal(frame.url):
        return None
    form = (frame.locator("form:visible")
            .filter(has=frame.locator(TYPE_SELECTOR))
            .filter(has=frame.locator(SUBTYPE_SELECTOR))
            .filter(has=frame.locator(PRIMARY_FILE_SELECTOR))
            .filter(has=frame.get_by_role("button", name=CHECK_IN_BUTTON)))
    if form.count() != 1:
        return None
    if any(frame.locator(selector).count() != 1
           for selector in (TYPE_SELECTOR, SUBTYPE_SELECTOR, PRIMARY_FILE_SELECTOR)):
        return None
    return form


def open_aerospace_form(portal_frames):
    candidates = []
    for page, frame in portal_frames:
        links = frame.locator('li[id="MENU_A_NEW_CHECK_IN"] a[target="contentFrame"][href]')
        for link in links.all():
            url = urljoin(frame.url, link.get_attribute("href") or "")
            parts = urlsplit(url)
            query = parse_qs(parts.query, keep_blank_values=True)
            if (on_portal(url) and parts.path == "/urm/idcplg"
                    and query.get("IdcService") == ["CHECKIN_NEW_FORM"]
                    and query.get("dpTriggerValue") == [CHECK_IN_TRIGGER]):
                candidates.append((page, url))
    if len(candidates) != 1:
        raise ValueError(f"Could not identify one {CHECK_IN_PROFILE} New Check-In link. "
                         "Keep one signed-in portal window open, or open the blank form manually.")

    page, url = candidates[0]
    targets = [frame for frame in page.frames if frame.name == "contentFrame"]
    if len(targets) != 1:
        raise ValueError(f"Could not identify one {CHECK_IN_PROFILE} New Check-In form area.")
    frame = targets[0]
    frame.goto(url, wait_until="domcontentloaded")
    if not on_portal(frame.url):
        raise ValueError("New Check-In left the portal. Sign in and retry.")
    frame.locator(PRIMARY_FILE_SELECTOR).wait_for(state="visible")
    if check_in_form(frame) is None:
        raise ValueError("New Check-In opened but the expected form could not be identified.")
    return page, frame


def locate_form(context, *, open_blank=False):
    portal_frames = [(page, frame) for page in context.pages for frame in page.frames
                     if on_portal(frame.url)]
    recognized = []
    for page, frame in portal_frames:
        if check_in_form(frame) is not None:
            recognized.append((page, frame))
    if not recognized:
        if open_blank:
            if any(frame.locator(PRIMARY_FILE_SELECTOR).count() for _, frame in portal_frames):
                raise ValueError("A Check In form is already open but could not be identified. "
                                 "Review that form in the portal before retrying.")
            return open_aerospace_form(portal_frames)
        raise ValueError("No Check In form found in this connected Edge session. "
                         "Open New Check-in from the portal menu in this work profile.")
    available = [
        (page, frame) for page, frame in recognized
        if frame.locator(PRIMARY_FILE_SELECTOR).evaluate("input => input.files.length") == 0
    ]
    if not available:
        raise ValueError("The Check In form already has a selection in Primary File. "
                         "Open a fresh New Check-in form.")
    if len(available) > 1:
        raise ValueError(f"Found {len(available)} Check In forms with no file selected. "
                         "Close the extra check-in tabs or windows and retry.")
    return available[0]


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
    if check_in_form(frame) is None:
        raise ValueError("Return to New Check-in before selecting the PDF.")
    control = frame.locator(PRIMARY_FILE_SELECTOR)
    control.wait_for(state="visible")
    if control.evaluate("input => input.files.length"):
        raise ValueError("Primary File already has a selection. Clear it or use a blank form.")
    control.set_input_files(str(path))
    selected = control.evaluate("input => Array.from(input.files, file => file.name)")
    if selected != [path.name]:
        raise ValueError("The Primary File selection could not be verified.")


REVIEW_CONTROLS = """({saved, savePath}) => {
    let busy = false;
    let connected = true;
    let checking = false;
    const panel = document.querySelector("#review-controls");
    const reviewStatus = document.querySelector("#review-status");
    const save = document.querySelector("#save-review");
    const load = document.querySelector("#load-review");
    load.closest("label").hidden = true;
    const rows = new Map();
    let banner = document.querySelector("#edge-connection");
    if (!banner) {
        banner = document.createElement("p");
        banner.id = "edge-connection";
        banner.setAttribute("role", "status");
        panel.before(banner);
    }
    const showConnection = () => {
        banner.style.cssText = "padding:1rem;font-weight:700;border-left:5px solid currentColor";
        banner.style.background = connected ? "#d9f4e5" : "#fff1c6";
        banner.style.color = connected ? "#145737" : "#623700";
        banner.textContent = connected
            ? "Edge connected · Save review, then use Ready for entry"
            : "Review only · Edge not connected. Reopen this report with Check In Scans.";
    };
    function valuesFor(row) {
        return Object.fromEntries(row.inputs.map(input => [input.dataset.field, input.value.trim()]));
    }
    function refreshButtons() {
        save.disabled = busy || !connected;
        for (const [name, row] of rows) {
            const entries = Object.entries(valuesFor(row));
            const ready = entries.every(([field, value]) => value && saved[name]?.[field] === value);
            row.button.disabled = busy || !connected || row.filled || !ready;
            if (!row.filled && connected && !busy) {
                row.button.title = ready ? "Fill the portal form" : "Complete the fields and click Save review first";
            }
        }
    }
    function disconnect() {
        connected = false;
        showConnection();
        refreshButtons();
    }
    for (const record of document.querySelectorAll("details[data-file]")) {
        const name = record.dataset.file;
        const inputs = [...record.querySelectorAll("input[data-field]")];
        const status = record.querySelector(".copy-status");
        const oldCheckbox = record.querySelector(".ready");
        if (oldCheckbox) oldCheckbox.closest("label").hidden = true;
        for (const input of inputs) {
            if (typeof saved[name]?.[input.dataset.field] === "string") {
                input.value = saved[name][input.dataset.field];
                input.dispatchEvent(new Event("input", {bubbles: true}));
            }
        }
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = "Ready for entry";
        button.style.marginBottom = "0.5rem";
        status.before(button);
        const row = {button, inputs, filled: false};
        rows.set(name, row);
        for (const input of inputs) {
            input.addEventListener("input", () => {
                reviewStatus.textContent = "Unsaved edits. Click Save review before filling.";
                refreshButtons();
            });
        }
        button.addEventListener("click", async () => {
            if (button.disabled) return;
            busy = true;
            refreshButtons();
            status.textContent = "Filling the portal form…";
            try {
                const response = await window.reviewEdgeAction("fill", {name, values: valuesFor(row)});
                status.textContent = response.message;
                if (response.filled) {
                    row.filled = true;
                    record.dataset.formFilled = "true";
                    button.textContent = "Form filled";
                    record.querySelector(".record-status").textContent = "Form filled";
                    for (const input of inputs) input.readOnly = true;
                }
            } catch {
                disconnect();
                status.textContent = "Connection lost. Check the portal form before retrying.";
            } finally {
                busy = false;
                refreshButtons();
            }
        });
    }
    save.onclick = async () => {
        busy = true;
        refreshButtons();
        try {
            const snapshot = Object.fromEntries([...rows].map(([name, row]) => [name, valuesFor(row)]));
            const response = await window.reviewEdgeAction("save", snapshot);
            if (response.saved) saved = snapshot;
            reviewStatus.textContent = response.message;
        } catch {
            disconnect();
            reviewStatus.textContent = "Could not save. Keep this tab open to retain your edits.";
        } finally {
            busy = false;
            refreshButtons();
        }
    };
    reviewStatus.textContent = Object.keys(saved).length
        ? "Saved review loaded from " + savePath
        : "Click Save review to save your values beside this report before filling.";
    showConnection();
    refreshButtons();
    const timer = setInterval(async () => {
        if (!connected) { clearInterval(timer); return; }
        if (busy || checking) return;
        checking = true;
        let timeout;
        try {
            const reply = await Promise.race([
                window.reviewEdgeAction("ping", null),
                new Promise(resolve => { timeout = setTimeout(() => resolve(null), 4000); })
            ]);
            if (!reply?.connected) disconnect();
        } catch {
            disconnect();
        } finally {
            clearTimeout(timeout);
            checking = false;
        }
    }, 3000);
}"""


def write_saved_review(path, batch, values):
    payload = {
        "version": 1, "batch": batch,
        "review": [{"file": name, "values": record, "ready": False}
                   for name, record in values.items()],
    }
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=".scanning-review-", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, indent=2)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def run_review_tab(context, report_path, pdf_folder, expect, playwright_error,
                   document_type="routers-travelers", *, expected_batch=None):
    profile = PROFILES[document_type]
    fields = profile[2]
    if expected_batch is None:
        pdf_folder, _, expected_batch = select_review_batch(report_path, pdf_folder, document_type)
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

    save_path = report_path.resolve().with_name(report_path.stem + "_review.json")

    def valid_values(values):
        return (isinstance(values, dict) and set(values) == set(fields)
                and all(isinstance(value, str) for value in values.values()))

    saved = {}
    if save_path.exists():
        try:
            review = json.loads(save_path.read_text(encoding="utf-8-sig"))
            if (review["version"] != 1 or review["batch"] != expected_batch
                    or not isinstance(review["review"], list)):
                raise ValueError("Review batch does not match.")
            for entry in review["review"]:
                if entry["file"] not in names or not valid_values(entry["values"]):
                    raise ValueError("Review fields do not match.")
                saved[entry["file"]] = entry["values"]
        except (ValueError, TypeError, KeyError) as error:
            raise ValueError(f"Could not load the saved review at {save_path}: {error}") from error

    filled = set()

    def review_action(source, action, payload):
        nonlocal saved
        if (source["page"] != report_tab or source["frame"] != report_tab.main_frame
                or source["frame"].url != report_url):
            return {"message": "Open the original review report to continue."}
        if action == "ping":
            return {"connected": True}
        if action == "save":
            if (not isinstance(payload, dict) or set(payload) != names
                    or not all(valid_values(record) for record in payload.values())):
                return {"message": "The report values could not be saved."}
            try:
                write_saved_review(save_path, expected_batch, payload)
            except OSError as error:
                return {"message": f"Save failed. Your edits are still in this tab. {error}"}
            saved = payload
            return {"saved": True, "message": f"Saved to {save_path}"}
        if action != "fill" or not isinstance(payload, dict):
            return {"message": "Unknown review action."}
        filename, values = payload.get("name"), payload.get("values")
        if (not isinstance(filename, str) or filename not in names or not valid_values(values)
                or not all(value.strip() for value in values.values())):
            return {"message": "Complete all required values before filling."}
        if saved.get(filename) != values:
            return {"message": "Click Save review before filling this record."}
        if document_type == "call-sheets" and len(values["call_no"]) > 30:
            return {"message": "Call No must be 30 characters or fewer."}
        if filename in filled:
            return {"message": "Form already filled for this record in this session."}
        try:
            pdf = matching_pdf(pdf_folder, filename)
            portal, frame = locate_form(context, open_blank=True)
            file_input = frame.locator(PRIMARY_FILE_SELECTOR)
            file_input.wait_for(state="visible")
            if file_input.evaluate("input => input.files.length"):
                raise ValueError("Primary File already has a selection. Open a fresh check-in form.")
            fill_form(frame, values, expect, profile)
            select_pdf(frame, pdf)
            for field, (_, name) in fields.items():
                expect(frame.locator(f'input[type="text"][name="{name}"]:visible')).to_have_value(values[field])
            portal.bring_to_front()
        except (OSError, ValueError, playwright_error, AssertionError) as error:
            message = str(error).splitlines()
            return {"message": f"Fill stopped. {message[0] if message else 'Check the portal form.'}"}
        filled.add(filename)
        return {"filled": True,
                "message": "Form filled and PDF selected. Verify the portal form and click Check In there."}

    report_tab.expose_binding("reviewEdgeAction", review_action)
    report_tab.evaluate(REVIEW_CONTROLS, {"saved": saved, "savePath": str(save_path)})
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
    parser.add_argument("--document-type", choices=PROFILES)
    parser.add_argument("--pick-pdf-folder", choices=("dialog", "text"),
                        help="Ask for the PDF folder when the report's batch cannot be found")
    args = parser.parse_args()
    if not args.review_tab and args.document_type not in (None, "routers-travelers"):
        parser.error("Use the review tab for this document type.")
    attach_existing = args.attach or args.attach_work_profile
    if args.review_tab:
        if not args.attach_work_profile:
            parser.error("--review-tab requires --attach-work-profile.")
        if args.review_file.suffix.lower() != ".html" or not args.review_file.is_file():
            parser.error("Choose the existing HTML report for --review-tab.")
        choose_folder = None
        if args.pick_pdf_folder:
            from scanning_menu import choose_path

            def choose_folder():
                return choose_path("Choose the folder containing the batch PDFs", args.review_file.parent,
                                   text_only=args.pick_pdf_folder == "text")
        try:
            batch = select_review_batch(args.review_file, args.pdf_folder, args.document_type, choose_folder)
        except (OSError, ValueError) as error:
            parser.error(str(error))
        if batch is None:
            return
        args.pdf_folder, args.document_type, expected_batch = batch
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
                    run_review_tab(context, args.review_file, args.pdf_folder, expect, Error,
                                   args.document_type, expected_batch=expected_batch)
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
