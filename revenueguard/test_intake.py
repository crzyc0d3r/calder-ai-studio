"""Exercise the public file boundary using in-memory evidence."""
import base64
import io
import unittest
import zipfile
from unittest.mock import patch

from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from revenueguard import intake


def upload(name, content):
    if isinstance(content, str):
        content = content.encode()
    return dict(name=name, content=base64.b64encode(content).decode())


def spreadsheet(sheets):
    book = Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return upload("Work.xlsx", buffer.getvalue())


def package(parts):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in parts.items():
            archive.writestr(name, value)
    return upload("Rates.docx", buffer.getvalue())


def pdf(*labels):
    writer = PdfWriter()
    for label in labels:
        page = writer.add_blank_page(width=300, height=150)
        if not label:
            continue
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        fonts = DictionaryObject({NameObject("/F1"): font})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 10 100 Td ({label}) Tj ET".encode())
        page[NameObject("/Contents")] = stream
    buffer = io.BytesIO()
    writer.write(buffer)
    return upload("Terms.pdf", buffer.getvalue())


class IntakeTests(unittest.TestCase):
    def test_all_record_types_and_exact_cents(self):
        data = ("\ufeffkind,order,customer,amount,accepted,reference\r\n"
                'contract,,Summit,"$1,023.45",signed,CT-3\r\n'
                "work,WO4,Summit,,YES,\r\n"
                "invoice,WO4,,50,,IN7\r\n"
                "credit,WO4,,0.01,no,CR1\r\n"
                "receipt,WO4,,USD 15.1,,R1\r\n"
                "waiver,WO4,,,0,WX1\r\n")
        result = intake.parse_files([upload("Evidence.CSV", data)])
        rows = result["records"]
        self.assertEqual(result["documents"], [])
        self.assertEqual([r["amount"] for r in rows], [102345, None, 5000, 1, 1510, None])
        self.assertEqual([r["accepted"] for r in rows], [True, True, None, False, None, False])
        self.assertEqual(rows[2], dict(kind="invoice", order="WO4", customer="", amount=5000,
                                       accepted=None, reference="IN7", source="Evidence.CSV · row 4"))

    def test_inferred_registers_and_header_aliases(self):
        rows = intake.parse_files([
            upload("Jobs.csv", "Work Order,Rate USD,Signed\nWO-3,900,yes"),
            upload("Invoices.csv", "work_order,invoice_id,amount_cents\nWO-3,IN4,900"),
            upload("Payments.csv", "wo,receiptID,amount\nWO-3,P234,8.55 USD"),
            upload("Credits.csv", "job_id,credit_usd,approved,ref\nWO-3,9.9,no,CC1"),
            upload("Waivers.csv", "order,waiver_id,countersigned\nWO-3,W33,no"),
            upload("Terms.csv", "Client,rate\nMaine,900")
        ])["records"]
        self.assertEqual([r["kind"] for r in rows], ["work", "invoice", "receipt", "credit",
                                                      "waiver", "contract"])
        self.assertEqual([r["amount"] for r in rows], [90000, 900, 855, 990, None, 90000])
        self.assertEqual(rows[2]["order"], "WO-3")
        self.assertEqual(rows[1]["reference"], "IN4")

    def test_excel_sheets_numeric_amounts_and_blank_trailing_cells(self):
        book = spreadsheet({"Orders": [["Order", "Accepted", "Amount"], ["A", True, 1.2], ["B", False]],
                            "Bills": [["order", "invoice id", "usd"], ["A", "B1", 1.19]]})
        rows = intake.parse_files([book])["records"]
        self.assertEqual([x["amount"] for x in rows], [120, None, 119])
        self.assertEqual(rows[2]["source"], "Work.xlsx · Bills · row 2")
        self.assertFalse(rows[1]["accepted"])

    def test_excel_formula_invalidates_batch(self):
        book = spreadsheet({"Orders": [["Order", "Accepted", "Amount"], ["A", True, "=1+2"]]})
        with self.assertRaisesRegex(ValueError, "formulas"):
            intake.parse_files([upload("good.csv", "wo,accepted\nA,true"), book])

    def test_pdf_page_sources_word_body_and_text(self):
        doc = package({"word/document.xml": """
        <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <w:body><w:p><w:r><w:t>Signed</w:t></w:r><w:r><w:t> rate</w:t></w:r></w:p>
        <w:p><w:r><w:t>$400.00</w:t><w:br/><w:t>Per job.</w:t></w:r></w:p></w:body></w:document>"""})
        result = intake.parse_files([pdf("Amendment", "Work order five"), doc,
                                     upload("Signoff.md", "\ufeffSigned"), upload("Notes.txt", "Résumé")])
        self.assertEqual(result["records"], [])
        self.assertEqual(result["documents"], [
            dict(source="Terms.pdf · p. 1", text="Amendment"),
            dict(source="Terms.pdf · p. 2", text="Work order five"),
            dict(source="Rates.docx", text="Signed rate\n$400.00\nPer job."),
            dict(source="Signoff.md", text="Signed"),
            dict(source="Notes.txt", text="Résumé")])

    def test_rejects_unreadable_or_incomplete_documents(self):
        for file in [pdf("Valid", ""), upload("x.pdf", b"no"), upload("x.docx", "invalid"),
                     upload("x.xlsx", "invalid"), upload("x.md", b"\xff"), upload("x.txt", "\0")]:
            with self.subTest(name=file["name"]), self.assertRaises(ValueError):
                intake.parse_files([file])

    def test_archive_bounds_and_unsafe_entries(self):
        for parts, message in [
                ({"../unsafe": "x"}, "regular Office"),
                ({"word/document.xml": "<!DOCTYPE xml>"}, "entity declarations"),
                ({"xl/vbaProject.bin": "x"}, "regular Office"),
                ({str(n): "" for n in range(257)}, "256 parts")]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                intake.parse_files([package(parts)])

    def test_invalid_table_never_partially_imports(self):
        for row in ["work,A,,unsure,", "invoice,A,10,,", "invoice,,10,,R",
                    "credit,A,0.111,yes,X", "receipt,A,-1,,X", "contract,,1,,",
                    "other,A,10,yes,X", "contract,A,1e2,,", "work,A,\"1,2\",,",
                    "work,A,10000000000,,", "work,A,10,yes", "work,A,10,yes,,extra"]:
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, "row 3"):
                intake.parse_files([upload("rows.csv", "kind,order,amount,accepted,reference\n"
                                            "work,B,200,yes,\n" + row)])
        for headings in ["order,unknown", "amount,rate", "order,order", "amount,cents", "order,amount"]:
            with self.subTest(headings=headings), self.assertRaises(ValueError):
                intake.parse_files([upload("bad.csv", headings + "\nA,3")])

    def test_misleading_headers_and_conflicting_evidence_are_rejected(self):
        for csv in ["kind,order,invoice_id,amount\ncredit,B,INV1,2",
                    "order,invoice_amount,receipt_id\nA,12,INV1",
                    "customer,amount\nMaine,55",
                    "order,accepted,amount (€)\nA,yes,19.25"]:
            with self.subTest(csv=csv), self.assertRaises(ValueError):
                intake.parse_files([upload("misleading.csv", csv)])

    def test_payload_and_aggregate_limits(self):
        note = upload("one.txt", "01234567")
        for files in [None, [], [None], [dict(name="x.txt", content="!")],
                      [note, upload("One.txt", "duplicate")], [upload("../x.csv", "a")],
                      [upload("test.xlsm", "a")], [upload("x.csv", "")], [note] * 17]:
            with self.subTest(files=files), self.assertRaises(ValueError):
                intake.parse_files(files)
        with patch.object(intake, "MAX_FILE", 7), self.assertRaisesRegex(ValueError, "4 MiB"):
            intake.parse_files([note])
        for limit in ("MAX_TEXT", "MAX_BATCH"):
            with patch.object(intake, limit, 10), self.assertRaises(ValueError):
                intake.parse_files([note, upload("two.txt", "123")])
        with self.assertRaisesRegex(ValueError, "1,000 records"):
            intake.parse_files([upload("a.csv", "wo,accepted\n" + "W1,yes\n" * 1000),
                                upload("b.csv", "wo,accepted\nW2,yes")])


if __name__ == "__main__":
    unittest.main()
