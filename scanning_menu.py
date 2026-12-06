"""Extract a document batch, measure a PDF, or open the Edge review tab."""

import argparse
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
DOCUMENT_TYPES = ("receivers", "routers-travelers", "call-sheets", "shipper-worksheets")
EXTRACTABLE = {"receivers", "routers-travelers", "shipper-worksheets"}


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text-paths", action="store_true", help="Enter paths in the terminal")
    args = parser.parse_args()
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
        if document_type in EXTRACTABLE:
            print("  1. Extract a batch")
        else:
            print("This layout still needs field measurements.")
        print("  2. Measure a sample PDF")
        if document_type in EXTRACTABLE:
            print("  3. Open review report with Fill in Edge")
        print("  0. Back")
        action = input("Select an action: ").strip()
        if action == "3" and document_type in EXTRACTABLE:
            report = choose_path("Choose the HTML review report", last_output or last_input,
                                 filetype=("HTML reports", "*.html"), text_only=args.text_paths)
            if report is None:
                continue
            if report.suffix.lower() != ".html" or not report.is_file():
                print("Choose an existing HTML report.")
                continue
            from edge_form_helper import report_batch_folder

            folder = report_batch_folder(report)
            if folder is None:
                folder = choose_path("Choose the original PDF batch folder", last_input,
                                     text_only=args.text_paths)
                if folder is None:
                    continue
            if not folder.is_dir():
                print("Input folder not found.")
                continue
            last_output = report.resolve().parent
            last_input = folder.resolve()
            print("Keep your work Edge window open with debugging enabled and a blank New Check-in tab.")
            run("edge_form_helper.py", report, "--review-tab", "--attach-work-profile",
                "--pdf-folder", last_input, "--document-type", document_type)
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
        elif action == "1" and document_type in EXTRACTABLE:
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
