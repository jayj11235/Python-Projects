"""Extract a document batch, measure a PDF, or open the Edge review tab."""

import argparse
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
DOCUMENT_TYPES = ("receivers", "routers-travelers", "call-sheets", "shipper-worksheets")


def choose_path(title, initial, *, filetype=None, text_only=False):
    if not text_only:
        try:
            import tkinter as tk
            from tkinter import filedialog
        except ImportError:
            pass
        else:
            try:
                root = tk.Tk()
                try:
                    root.withdraw()
                    options = {"parent": root, "title": title}
                    if initial.is_dir():
                        options["initialdir"] = str(initial)
                    if filetype:
                        selected = filedialog.askopenfilename(
                            filetypes=[filetype], **options,
                        )
                    else:
                        selected = filedialog.askdirectory(mustexist=True, **options)
                    return Path(selected) if selected else None
                finally:
                    root.destroy()
            except tk.TclError:
                pass
        print("The file picker is unavailable. Enter a path instead.")

    entered = input(f"{title} (blank to go back): ").strip().strip('"')
    return Path(entered).expanduser() if entered else None


def output_path(folder, name):
    path = folder / f"{name}.html"
    number = 2
    while path.exists():
        path = folder / f"{name}_{number}.html"
        number += 1
    return path


def run(script, *paths):
    result = subprocess.run([sys.executable, str(TOOLS / script), *map(str, paths)])
    return result.returncode == 0


def open_review_report(initial, *, text_only, document_type=None):
    report = choose_path("Choose the HTML review report", initial,
                         filetype=("HTML reports", "*.html"), text_only=text_only)
    if report is None:
        return initial
    options = ["--review-tab", "--attach-work-profile", "--pick-pdf-folder",
               "text" if text_only else "dialog"]
    if document_type is not None:
        options.extend(("--document-type", document_type))
    print("Keep your signed-in portal window open in Edge with debugging enabled.", flush=True)
    run("edge_form_helper.py", report, *options)
    return report.resolve().parent


def operator_menu(text_only):
    initial = Path.cwd()
    while True:
        print("\nCheck In Scans")
        print("  1. Open review report")
        print("  0. Exit")
        choice = input("Select an action: ").strip()
        if choice == "0":
            return
        if choice == "1":
            initial = open_review_report(initial, text_only=text_only)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text-paths", action="store_true", help="Enter paths in the terminal")
    parser.add_argument("--operator", action="store_true", help="Open the Check In Scans menu")
    args = parser.parse_args()
    if args.operator:
        operator_menu(args.text_paths)
        return
    last_input = Path.cwd()
    last_output = None

    while True:
        print("\nDocument type")
        for number, document_type in enumerate(DOCUMENT_TYPES, 1):
            print(f"  {number}. {document_type}")
        print("  0. Exit")
        choice = input("Select a type: ").strip()
        if choice == "0":
            return
        if choice not in ("1", "2", "3", "4"):
            continue
        document_type = DOCUMENT_TYPES[int(choice) - 1]
        print("  1. Extract a batch")
        print("  2. Measure a sample PDF")
        print("  3. Open review report with Fill in Edge")
        print("  0. Back")
        action = input("Select an action: ").strip()
        if action == "3":
            last_output = open_review_report(last_output or last_input, text_only=args.text_paths,
                                             document_type=document_type)
            continue
        if action == "2":
            sample = choose_path("Choose a sample PDF", last_input, filetype=("PDF files", "*.pdf"),
                                 text_only=args.text_paths)
            if sample is None:
                continue
            if not sample.is_file():
                print("Sample PDF not found.")
                continue
            last_input = sample.resolve().parent
            script = "measure_pdf.py"
            source = sample
            report_name = f"{document_type}_{sample.stem}_measurements"
            extra_args = ()
        elif action == "1":
            folder = choose_path("Choose the input PDF folder", last_input, text_only=args.text_paths)
            if folder is None:
                continue
            if not folder.is_dir():
                print("Input folder not found.")
                continue
            source = folder.resolve()
            last_input = source
            script = "document_extract.py"
            report_name = f"{source.parent.name}_{source.name}"
            extra_args = ("--document-type", document_type)
        else:
            continue

        output = choose_path("Choose where to save the HTML report", last_output or last_input,
                             text_only=args.text_paths)
        if output is None:
            continue
        if not output.is_dir():
            print("Output folder not found.")
            continue
        last_output = output.resolve()
        target = output_path(last_output, report_name)
        if run(script, source, target, *extra_args):
            print(f"Open in Edge: {target}")



if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print()
