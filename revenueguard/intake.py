"""Read a bounded batch of billing evidence without writing uploaded files to disk."""
import base64
import csv
import io
import re
import zipfile
from decimal import Decimal
from pathlib import PurePosixPath

from defusedxml import ElementTree
from openpyxl import load_workbook
from pypdf import PdfReader


MAX_FILE = 4 * 1024**2
MAX_BATCH = 2 * MAX_FILE
MAX_RECORDS = 1_000
MAX_TEXT = 120_000

_COLUMNS = {
    "kind": "kind type record_type record_kind document_type",
    "order": "order order_id work_order work_order_id work_order_number wo wo_id job_id",
    "customer": "customer customer_name customer_id client client_name account account_name",
    "amount": "amount amount_usd usd rate rate_usd fee fee_usd total total_usd price unit_price "
              "invoice_usd invoice_amount credit_usd credit_amount receipt_usd payment_usd "
              "contract_rate receipt_amount payment_amount",
    "cents": "cents amount_cents rate_cents",
    "accepted": "accepted approved signed countersigned sign_off signed_off acceptance",
    "reference": "reference ref document_id invoice_id invoice_number invoice_no invoice credit_id "
                 "credit_note credit_memo receipt_id receipt_number payment_id waiver_id amendment_id "
                 "contract_id agreement_id",
}
_FIELDS = {alias: key for key, aliases in _COLUMNS.items() for alias in aliases.split()}
_KINDS = {
    "work": "work work_order job service installation",
    "invoice": "invoice bill",
    "credit": "credit credit_note credit_memo",
    "receipt": "receipt payment",
    "contract": "contract agreement",
    "waiver": "waiver",
}
_TYPES = {alias: key for key, aliases in _KINDS.items() for alias in aliases.split()}


def _key(value):
    value = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", value)
    return re.sub(r"[\s._-]+", "_", value.casefold()).strip("_")


def _kind(headers, fields):
    hints = {_TYPES[h.split("_")[0]] for h in headers
             if h.split("_")[0] in _TYPES and _FIELDS.get(h) in ("reference", "amount")}
    if len(hints) == 1:
        return hints.pop()
    if hints:
        raise ValueError("Conflicting headings. Use a kind column with neutral amount and reference headings.")
    if "kind" in fields:
        return None  # A mixed register labels each row explicitly.
    if "order" in fields and "accepted" in fields:
        return "work"
    if "order" not in fields and "customer" in fields and {"rate", "rate_usd", "rate_cents"} & set(headers):
        return "contract"
    raise ValueError("Add a kind column to identify work, invoice, credit, receipt, waiver or contract.")


def _money(row):
    if "cents" in row:
        value = row["cents"]
        if value and not re.fullmatch(r"[0-9]{1,12}", value):
            raise ValueError("Use whole nonnegative cents in the cents column.")
        return int(value) if value else None
    value = row.get("amount", "")
    if not value:
        return None
    match = re.fullmatch(r"(?:\$ *|USD +)?([0-9]{1,10}|[0-9]{1,3}(?:,[0-9]{3}){1,3})"
                         r"(\.[0-9]{1,2})?(?: +(?:USD|dollars?))?", value, re.IGNORECASE)
    if not match or len(match[1].replace(",", "")) > 10:
        raise ValueError("Use nonnegative USD amounts with up to ten digits and two decimal places.")
    return int(Decimal(match[1].replace(",", "") + (match[2] or "")) * 100)


def _record(row, inferred, source):
    kind = _TYPES.get(_key(row["kind"])) if "kind" in row else inferred
    if not kind:
        raise ValueError("Choose work, invoice, credit, receipt, waiver or contract as kind.")
    if inferred and kind != inferred:
        raise ValueError(f"The record kind conflicts with the {inferred} headings.")
    order, customer, ref = (row.get(key, "") for key in ("order", "customer", "reference"))
    if not order and not (kind == "contract" and customer):
        raise ValueError("Specify a work order, or a customer for a contract.")
    if kind in ("invoice", "credit", "receipt") and not ref:
        raise ValueError(f"Add a {kind} reference.")
    amount = _money(row)
    if kind not in ("work", "waiver") and amount is None:
        raise ValueError(f"Provide the {kind} amount in USD.")
    accepted = row.get("accepted", "").casefold()
    if accepted in ("yes", "y", "true", "1", "accepted", "signed", "approved"):
        accepted = True
    elif accepted in ("no", "n", "false", "0", "rejected", "unsigned", "declined"):
        accepted = False
    elif accepted:
        raise ValueError("Use yes, no or an empty cell for the acceptance or signature.")
    else:
        accepted = None
    return dict(kind=kind, order=order, customer=customer, amount=amount, accepted=accepted,
                reference=ref, source=source)


def _table(rows, label, records):
    start = len(records)
    fields = None
    for number, values in rows:
        source = f"{label} · row {number}"
        if number > MAX_RECORDS + 100 or len(values) > 64:
            raise ValueError(f"{source} — Use a table within 1,100 rows and 64 columns.")
        cells = ["" if value is None else str(value).strip() for value in values]
        if not any(cells):
            continue
        if any(len(cell) > 180 or re.search(r"[\x00-\x1f\x7f]", cell) for cell in cells):
            raise ValueError(f"{source} — Use single-line values up to 180 characters.")
        if fields is None:
            headers = [_key(cell) for cell in cells]
            fields = [_FIELDS.get(header) for header in headers]
            if None in fields:
                raise ValueError(f"{source} — Unrecognized column {cells[fields.index(None)]!r}. "
                                 "Use kind, order, customer, amount, accepted and reference.")
            if len(set(fields)) != len(fields) or {"amount", "cents"} <= set(fields):
                raise ValueError(f"{source} — Use only one column per field.")
            inferred = _kind(headers, fields)
            continue
        if len(cells) != len(fields):
            raise ValueError(f"{source} — The row width does not match the headings.")
        if len(records) >= MAX_RECORDS:
            raise ValueError("Import up to 1,000 records per investigation.")
        try:
            records.append(_record(dict(zip(fields, cells)), inferred, source))
        except ValueError as exc:
            raise ValueError(f"{source} — {exc}") from exc
    if len(records) == start:
        raise ValueError(f"{label} — Include headings and at least one record.")


def _office(raw):
    """Preflight the OOXML package before handing it to any document parser."""
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if len(entries) > 256 or sum(i.file_size for i in entries) > 16 * 1024**2:
            raise ValueError("Use an Office file with up to 256 parts and 16 MiB expanded.")
        names = set()
        for entry in entries:
            path = PurePosixPath(entry.filename)
            if (entry.flag_bits & 1 or path.is_absolute() or ".." in path.parts
                    or "\\" in entry.filename or ":" in entry.filename
                    or entry.filename.casefold() in names or path.name.lower() == "vbaproject.bin"):
                raise ValueError("Use a regular Office file without macros or encryption.")
            names.add(entry.filename.casefold())
            if entry.filename.endswith((".xml", ".rels")):
                xml = archive.read(entry).replace(b"\x00", b"")
                if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
                    raise ValueError("XML document types and entity declarations are unsupported.")


def _sheet_rows(sheet):
    # Some Excel writers understate the dimension, which would silently hide rows.
    sheet.reset_dimensions()
    width = 0
    for number, cells in enumerate(sheet.iter_rows(), 1):
        if any(cell.data_type in ("f", "e") for cell in cells):
            raise ValueError(f"{sheet.title} · row {number} — Replace formulas or errors with values.")
        values = [c.value for c in cells]
        while values and values[-1] is None:
            values.pop()
        if values and not width:
            width = len(values)
        yield number, values + [None] * (width - len(values))


def _workbook(raw, name, records):
    _office(raw)
    book = load_workbook(io.BytesIO(raw), read_only=True, keep_links=False)
    try:
        if not book.worksheets or len(book.worksheets) != len(book.sheetnames):
            raise ValueError("Use a workbook containing data sheets only.")
        for sheet in book.worksheets:
            _table(_sheet_rows(sheet), f"{name} · {sheet.title}", records)
    finally:
        book.close()


def _docx(raw):
    _office(raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        root = ElementTree.fromstring(archive.read("word/document.xml"))
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    if any(root.find(f".//{w}{tag}") is not None for tag in ("ins", "del", "moveFrom", "moveTo", "altChunk")):
        raise ValueError("Resolve tracked changes and embedded documents before uploading.")
    # Preserve boundaries between clauses, including manual breaks inside a paragraph.
    separators = {w + "tab": "\t", w + "br": "\n", w + "cr": "\n", w + "p": "\n"}
    return "".join((node.text or "") if node.tag == w + "t" else separators.get(node.tag, "")
                   for node in root.iter())


def _pages(raw, name, extension):
    if extension == ".pdf":
        reader = PdfReader(io.BytesIO(raw), strict=True)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 80:
            raise ValueError("Provide an unencrypted PDF of 1–80 pages.")
        for index, page in enumerate(reader.pages, 1):
            yield f"{name} · p. {index}", page.extract_text()
    elif extension == ".docx":
        yield name, _docx(raw)
    else:
        yield name, raw.decode("utf-8-sig")


def parse_files(files):
    """Normalize one complete upload. A malformed file invalidates the whole batch."""
    if not isinstance(files, list) or not 1 <= len(files) <= 16:
        raise ValueError("Choose 1–16 evidence files.")
    names = set()
    records, documents = [], []
    size = characters = 0
    for file in files:
        if not isinstance(file, dict) or not isinstance(file.get("content"), str):
            raise ValueError("Each file needs a filename and base64 content.")
        name, content = file.get("name"), file["content"]
        if (not isinstance(name, str) or not name.strip() or len(name) > 150
                or re.search(r"[/\\:\x00-\x1f\x7f\ud800-\udfff]", name)
                or name.casefold() in names):
            raise ValueError("Supply distinct filenames up to 150 characters without paths.")
        names.add(name.casefold())
        extension = PurePosixPath(name).suffix.casefold()
        if extension not in (".csv", ".xlsx", ".pdf", ".docx", ".txt", ".md"):
            raise ValueError(f"{name} — Use CSV, XLSX, PDF, DOCX, TXT or Markdown.")
        if len(content) > ((MAX_FILE + 2) // 3) * 4:
            raise ValueError(f"{name} exceeds the 4 MiB file limit.")
        try:
            raw = base64.b64decode(content, validate=True)
        except ValueError:
            raise ValueError(f"{name} — Invalid base64 data.") from None
        size += len(raw)
        if not raw or len(raw) > MAX_FILE or size > MAX_BATCH:
            raise ValueError("Upload nonempty files up to 4 MiB each and 8 MiB in total.")
        try:
            if extension == ".csv":
                reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
                _table(((reader.line_num, row) for row in reader), name, records)
            elif extension == ".xlsx":
                _workbook(raw, name, records)
            else:
                for source, text in _pages(raw, name, extension):
                    if not text.strip() or re.search(r"[\x00\ud800-\udfff]", text):
                        raise ValueError(f"{source} — Supply readable text on every page. OCR scans first.")
                    characters += len(text)
                    if characters > MAX_TEXT:
                        raise ValueError("Upload at most 120,000 characters of document text.")
                    documents.append(dict(source=source, text=text.strip()))
        except UnicodeError:
            raise ValueError(f"{name} — Supply UTF-8 text.") from None
        except ValueError as exc:
            if str(exc).startswith(name):
                raise
            raise ValueError(f"{name} — {exc}") from exc
        except Exception:
            # Third-party readers raise many format-specific errors on malformed input.
            raise ValueError(f"{name} — Unable to read this file. Export it again or use CSV or TXT.") from None
    return dict(records=records, documents=documents)
