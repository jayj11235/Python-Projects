"""Fill one reviewed Routers-Travelers record in Edge for manual check-in."""

import argparse
import json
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
TYPE_SELECTOR = 'select[name="xRM_RecordType"]:visible'
SUBTYPE_SELECTOR = 'select[name="xMemo1"]:visible'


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
        raise ValueError("Open exactly one New Check-in form in the Edge window started by this pilot.")
    return candidates[0]


def fill_form(frame, values, expect):
    document_type = frame.locator(TYPE_SELECTOR)
    subtype = frame.locator(SUBTYPE_SELECTOR)
    if document_type.input_value() not in ("", TYPE):
        raise ValueError("Start from a blank check-in form, or select Manufacturing Records.")
    if subtype.input_value() not in ("", SUBTYPE):
        raise ValueError("Start from a blank check-in form, or select Routers-Travelers.")
    if document_type.input_value() != TYPE:
        document_type.select_option(value=TYPE)
    if subtype.input_value() != SUBTYPE:
        subtype.select_option(value=SUBTYPE)
    expect(document_type).to_have_value(TYPE)
    expect(subtype).to_have_value(SUBTYPE)

    controls = []
    for field, (label, name) in FIELDS.items():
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review_file", type=Path)
    parser.add_argument("--pdf-folder", type=Path, help="Select the matching PDF from this batch folder")
    attach_mode = parser.add_mutually_exclusive_group()
    attach_mode.add_argument("--attach", action="store_true",
                        help="Use a signed-in Edge window with local debugging enabled on port 9222")
    attach_mode.add_argument("--attach-work-profile", action="store_true",
                             help="Use the default Edge profile enabled through edge://inspect")
    args = parser.parse_args()
    attach_existing = args.attach or args.attach_work_profile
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
