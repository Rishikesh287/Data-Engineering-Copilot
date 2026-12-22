"""Bounded parsing for specifications, mappings, SQL, and OCR."""

import csv
import hashlib
import io
import itertools
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from dec.core.security import redact, sensitive_field
from dec.models import ParsedDocument

FIELDS = ("source_table", "source_column", "target_table", "target_column")
ALIASES = {
    "source_type": ("source_type", "source_data_type"),
    "business_key": ("business_key", "bk"),
    "mandatory": ("mandatory", "required", "is_mandatory"),
    "source_table": ("source_table", "src_table", "source_object"),
    "source_column": ("source_column", "src_column", "source_field"),
    "target_table": ("target_table", "tgt_table", "target_object"),
    "target_column": ("target_column", "tgt_column", "target_field"),
    "data_type": ("data_type", "target_data_type", "datatype", "target_type"),
    "nullable": ("nullable", "is_nullable"),
    "primary_key": ("primary_key", "pk", "is_key"),
    "transformation": ("transformation", "rule", "logic", "mapping_rule"),
}


def norm(x):
    return re.sub(r"[^a-z0-9]+", "_", str(x or "").strip().lower()).strip("_")


def row_text(row):
    return " | ".join(f"{k}: {v}" for k, v in row.items())


def table_rows(rows, settings):
    rows = iter(rows)
    header = next(rows, None)
    if not header:
        return [], []
    names = [norm(v) for v in header]
    if any(not n for n in names) or len(names) != len(set(names)):
        raise ValueError("Table headers must be unique and non-empty")
    if len(names) > 100:
        raise ValueError("Maximum 100 columns")
    result = []
    numbers = []
    for i, row in enumerate(rows):
        if (i + 1) * len(names) > settings.max_cells:
            raise ValueError("Table cell limit exceeded")
        if len(row) > len(names):
            raise ValueError("A row has more fields than its header")
        if not any(v is not None and str(v).strip() for v in row):
            continue
        numbers.append(i + 2)
        result.append(
            {
                n: "[REDACTED]"
                if sensitive_field(n)
                else redact(str(v if v is not None else "").strip())[:4000]
                for n, v in zip(names, list(row) + [""] * len(names))
            }
        )
    return result, numbers


def mapping_rows(rows, numbers, aliases=None):
    if not rows:
        return None
    headers = rows[0]
    aliases = aliases or {}
    if aliases.keys() - ALIASES.keys():
        raise ValueError("Unknown mapping header")
    fieldmap = {
        f: next((a for a in (*names, *(norm(x) for x in aliases.get(f, []))) if a in headers), None)
        for f, names in ALIASES.items()
    }
    matched = [v for v in fieldmap.values() if v]
    if len(set(matched)) != len(matched):
        raise ValueError("Conflicting mapping aliases")
    if not all(fieldmap[f] for f in FIELDS):
        return None
    out = []
    for i, row in zip(numbers, rows):
        a = {f: row.get(k, "") if k else "" for f, k in fieldmap.items()}
        a["row"] = i
        out.append(a)
    return out


def _validate_archive(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = z.infolist()
        if len(infos) > 5000 or sum(i.file_size for i in infos) > 80 * 1024 * 1024:
            raise ValueError("Office archive exceeds safe expansion limits")


def _ocr(page):
    if not shutil.which("tesseract"):
        raise ValueError("Scanned PDF requires Tesseract OCR on PATH")
    pix = page.get_pixmap(matrix=__import__("fitz").Matrix(1.7, 1.7))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "page.png"
        pix.save(str(path))
        run = subprocess.run(
            ["tesseract", str(path), "stdout", "-l", "eng"], capture_output=True, timeout=15, check=True
        )
        return run.stdout.decode("utf-8", errors="replace")


def pdf(data, settings, ext):
    pages = []
    tables = []
    mapping = []
    ocr_pages = 0
    import fitz

    with fitz.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass:
            raise ValueError("Encrypted PDF not supported")
        if len(doc) > settings.max_pages:
            raise ValueError("PDF page limit exceeded")
        for i, page in enumerate(doc):
            text = page.get_text().strip()
            if len(text) < 15:
                # Bound raster size to avoid extreme page allocation.
                if page.rect.width * page.rect.height > 4_000_000:
                    raise ValueError("PDF page dimensions exceed OCR limit")
                text = _ocr(page)
                ocr_pages += 1
            pages.append((f"Page {i + 1}", text))
    return pages, tables, mapping, ocr_pages


def word(data, settings, ext):
    pages = []
    tables = []
    mapping = []
    ocr_pages = 0
    _validate_archive(data)
    from docx import Document

    doc = Document(io.BytesIO(data))
    text = "\n".join(
        ("# " if p.style and p.style.name.startswith("Heading") else "") + p.text for p in doc.paragraphs
    )
    for t in doc.tables:
        text += "\n" + "\n".join(" | ".join(c.text for c in r.cells) for r in t.rows)
    pages = [("Document text", text)]
    return pages, tables, mapping, ocr_pages


def tabular(data, settings, ext):
    pages = []
    tables = []
    mapping = []
    ocr_pages = 0
    if ext == ".csv":
        tables = [("CSV", table_rows(csv.reader(io.StringIO(data.decode("utf-8-sig"))), settings))]
    else:
        _validate_archive(data)
        from openpyxl import load_workbook

        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
        try:
            if len(workbook.worksheets) > 20:
                raise ValueError("Worksheet limit exceeded")
            for ws in workbook.worksheets:
                if ws.max_column and ws.max_column > 100:
                    raise ValueError("Worksheet column limit exceeded")
                tables.append((redact(ws.title), table_rows(ws.iter_rows(values_only=True), settings)))
        finally:
            workbook.close()
    if sum(len(rows) * len(rows[0]) for _, (rows, _) in tables if rows) > settings.max_cells:
        raise ValueError("Workbook cell limit exceeded")
    for name, (rows, numbers) in tables:
        mapped = mapping_rows(rows, numbers, settings.mapping_aliases)
        if mapped:
            for r in mapped:
                mapping.append(dict(r, sheet=name))
        for i, row in zip(numbers, rows):
            pages.append((f"{name} • row {i}", row_text(row)))
    return pages, tables, mapping, ocr_pages


def plain(data, settings, ext):
    pages = []
    tables = []
    mapping = []
    ocr_pages = 0
    pages = [("Line 1", data.decode("utf-8-sig"))]
    return pages, tables, mapping, ocr_pages


PARSERS = {
    ".pdf": pdf,
    ".docx": word,
    ".csv": tabular,
    ".xlsx": tabular,
    **{x: plain for x in (".py", ".txt", ".sql", ".md")},
}
SUPPORTED = set(PARSERS)


def validate_file(filename, data, settings):
    if not filename or len(filename) > 240 or re.search(r"[\\/:\x00-\x1f]", filename):
        raise ValueError("Invalid file name")
    ext = Path(filename).suffix.lower()
    if ext not in PARSERS:
        raise ValueError("Unsupported file type")
    if not data or len(data) > settings.max_upload:
        raise ValueError("File is empty or too large")
    return ext


def parse(filename, data, settings):
    ext = validate_file(filename, data, settings)
    pages, tables, mapping, ocr_pages = PARSERS[ext](data, settings, ext)
    pages = [
        (loc, redact(t) if ext in (".sql", ".py") else redact(t).strip())
        for loc, t in pages
        if t.strip()
    ]
    if not pages:
        raise ValueError("No extractable text found")
    if sum(len(t) for _, t in pages) > 1_500_000:
        raise ValueError("Extracted character limit exceeded")
    chunks = []
    for loc, full in pages:
        boundaries = {0: ""}
        if ext in (".md", ".docx"):
            for m in re.finditer(r"(?m)^#{1,6}[ \t]+(.+)$", full):
                boundaries[m.start()] = m[1][:100]
        elif ext == ".sql":
            for m in re.finditer(r"(?i)(?:\bwith|,)\s*(\x60?\w+\x60?)\s+as\s*\(", full):
                boundaries[m.start(1)] = "CTE " + m[1]
        offsets = sorted(boundaries) + [len(full)]
        line = 1
        for lo, hi in itertools.pairwise(offsets):
            text = full[lo:hi]
            section = boundaries[lo]
            for start in range(0, len(text), 700):
                location = f"Line {line}" if loc == "Line 1" else loc
                if section:
                    location += " / " + section
                if text[start : start + 850].strip():
                    chunks.append({"location": location, "content": text[start : start + 850]})
                line += text[start : start + 700].count("\n")
    content = {
        "kind": "mapping" if mapping else "table" if tables else "sql" if ext == ".sql" else "document",
        "pages": [{"location": loc, "text": t} for loc, t in pages],
        "mapping": mapping,
        "tables": [{"name": n, "rows": r, "row_numbers": nums} for n, (r, nums) in tables],
        "ocr_pages": ocr_pages,
        "chunks": chunks,
    }

    return (
        filename,
        hashlib.sha256(data).hexdigest(),
        ParsedDocument.model_validate(content).model_dump(),
    )
