"""Read review report metadata and verify the source PDF batch."""

from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path


class ReportMetadata(HTMLParser):
    def __init__(self, report):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.folder = None
        self.fingerprint = ""
        self.fingerprint_format = ""
        self.in_title = False
        with report.open(encoding="utf-8-sig") as stream:
            self.feed(stream.read(65536))

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "meta" and attributes.get("name") == "scanning-batch-folder":
            folder = attributes.get("content")
            if folder and Path(folder).is_absolute():
                self.folder = Path(folder)
        if attributes.get("id") == "review-controls":
            self.fingerprint = attributes.get("data-batch", "")
            self.fingerprint_format = attributes.get("data-batch-format", "")

    def handle_data(self, data):
        if self.in_title:
            self.title += data

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False


def batch_pdfs(folder):
    return sorted((path for path in folder.iterdir()
                   if path.is_file() and path.suffix.lower() == ".pdf"),
                  key=lambda path: path.name)


def content_fingerprint(paths, document_type):
    fingerprint = sha256(document_type.encode("ascii"))
    for path in paths:
        fingerprint.update(b"\0" + path.name.encode("utf-8") + b"\0")
        pdf_hash = sha256()
        with path.open("rb") as pdf:
            for chunk in iter(lambda: pdf.read(1024 * 1024), b""):
                pdf_hash.update(chunk)
        fingerprint.update(pdf_hash.digest())
    return fingerprint.hexdigest()


def matches_batch(report, folder, document_type):
    if folder is None or not folder.is_dir():
        return False
    paths = batch_pdfs(folder)
    if not paths:
        return False
    if report.fingerprint_format == "content-v1":
        return report.fingerprint == content_fingerprint(paths, document_type)
    # Earlier reports used the original path, size and modification time.
    root = report.folder or folder
    fingerprint = sha256(str(root.resolve()).encode("utf-8"))
    if document_type != "receivers":
        fingerprint.update(b"\0" + document_type.encode("ascii"))
    for path in sorted(paths):
        info = path.stat()
        fingerprint.update(f"\0{path.name}\0{info.st_size}\0{info.st_mtime_ns}".encode("utf-8"))
    return report.fingerprint == fingerprint.hexdigest()
