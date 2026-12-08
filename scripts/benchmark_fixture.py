"""Write a small text-layer PDF and labeled benchmark questions using only Python."""
import argparse
import json
from pathlib import Path
from textwrap import wrap


def make_pdf(pages):
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for page in pages:
        number = len(objects) + 1
        kids.append(f"{number} 0 R")
        lines = [line for paragraph in page.splitlines() for line in wrap(paragraph, width=84)]
        if len(lines) > 55:
            raise ValueError("Fixture text exceeds the page.")
        def literal(line):
            return line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands = "\n".join(f"({literal(line)}) Tj T*" for line in lines)
        stream = f"BT /F1 10 Tf 13 TL 42 752 Td\n{commands}\nET".encode("ascii")
        objects.extend([
            (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {number + 1} 0 R "
             "/Resources << /Font << /F1 3 0 R >> >> >>").encode(),
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        ])
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(b"%d 0 obj\n" % i + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        pdf.extend(b"%010d 00000 n \n" % offset)
    pdf.extend(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return bytes(pdf)


def fixture():
    pages = [
        "ZX-201 coverage lasts two years except when",
        "the unit operates commercially. Commercial use requires a rider.",
        ("Keep the receipt with the shipment. " * 28
         + "The cobalt voucher allows returns. "
         + "An original receipt and a countersigned declaration from the regional manager are required. "
         + "Orders need a dated invoice. " * 28),
        "Filing exceptions appear on page 6.",
        "ZX-210 coverage lasts seven days.",
        "Appeals must reach the ombudsman within nine days.",
    ]
    name = "documind-benchmark.pdf"
    cases = [
        ("next-page qualification", "What is the ZX-201 coverage?", [
            (1, "ZX-201 coverage lasts two years except when"), (2, "the unit operates commercially.")]),
        ("within-page boundary", "What does the cobalt voucher require?", [
            (3, "cobalt voucher allows returns"), (3, "declaration from the regional manager")]),
        ("distant evidence", "What is the coverage duration and the ombudsman appeal deadline?", [
            (1, "coverage lasts two years"), (6, "within nine days")]),
        ("distant page reference", "Where are the filing exceptions?", [(6, "within nine days")]),
        ("lookalike identifier", "What is ZX-210 coverage?", [(5, "ZX-210 coverage lasts seven days")]),
        ("absent identifier", "What does ZX-999 cover?", []),
    ]
    return make_pdf(pages), [{"id": label, "file": name, "question": question,
                              "k": 2 if label == "distant evidence" else 1,
                              "gold": [{"page": page, "text": text} for page, text in gold]}
                             for label, question, gold in cases]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    directory.mkdir(parents=True, exist_ok=True)
    data, cases = fixture()
    (directory / cases[0]["file"]).write_bytes(data)
    (directory / "cases.json").write_text(json.dumps(cases, indent=2), encoding="utf8")
