"""Run a document batch or measure a sample PDF."""

import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
DOCUMENT_TYPES = ("receivers", "routers-travelers", "call-sheets", "shipper-worksheets")
EXTRACTABLE = {"receivers", "routers-travelers"}


def ask_path(prompt):
    return Path(input(prompt).strip().strip('"')).expanduser()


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
            print("  1. Extract a batch\n  2. Measure a sample PDF\n  0. Back")
        else:
            print("This layout still needs field measurements.")
            print("  2. Measure a sample PDF\n  0. Back")
        action = input("Select an action: ").strip()
        if action == "2":
            sample = ask_path("Sample PDF path: ")
            if not sample.is_file():
                print("Sample PDF not found.")
                continue
            output = ask_path("Output folder: ")
            if not output.is_dir():
                print("Output folder not found.")
                continue
            target = output_path(output, f"{document_type}_{sample.stem}_measurements")
            if run("measure_pdf.py", sample, target):
                print(f"Open in Edge: {target}")
        elif action == "1" and document_type in EXTRACTABLE:
            folder = ask_path("Input PDF folder: ")
            output = ask_path("Output folder: ")
            if not folder.is_dir() or not output.is_dir():
                print("Check that both folders exist.")
                continue
            folder = folder.resolve()
            target = output_path(output, f"{folder.parent.name}_{folder.name}")
            if run("document_extract.py", folder, target, "--document-type", document_type):
                print(f"Open in Edge: {target}")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print()
