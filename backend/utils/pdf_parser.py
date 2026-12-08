"""Isolated file extraction worker. Only this process imports PDFium."""

import csv
import io
import json
import re
import sys
import zipfile
from contextlib import closing
from xml.etree import ElementTree

from backend.core.limits import MAX_CHUNKS, MAX_CHUNK_CHARS, MAX_PAGES, MAX_UPLOAD_BYTES
from backend.utils.chunking import OVERLAP_CHARS, chunk_ranges

WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_XML_BYTES = 4 * 1024 * 1024
MAX_TEXT_CHARS = MAX_CHUNKS * MAX_CHUNK_CHARS


def read_pdf(data):
    import pypdfium2 as pdfium

    with pdfium.PdfDocument(data) as document:
        if len(document) > MAX_PAGES:
            raise ValueError(f"PDFs can contain at most {MAX_PAGES} pages.")
        for number in range(len(document)):
            with closing(document[number]) as page, closing(page.get_textpage()) as text_page:
                if text_page.count_chars() > MAX_TEXT_CHARS:
                    raise ValueError("The PDF contains too much text.")
                yield number + 1, text_page.get_text_bounded()


def read_docx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        info = archive.getinfo("word/document.xml")
        if info.file_size > MAX_XML_BYTES:
            raise ValueError("The Word document contains too much text.")
        xml = archive.read(info)
    if b"<!doctype" in xml.lower() or b"\x00" in xml:
        raise ValueError("The Word document uses unsupported XML.")
    document = ElementTree.fromstring(xml)
    paragraphs = [
        "".join(node.text or "" for node in paragraph.iter(f"{WORD}t"))
        for paragraph in document.iter(f"{WORD}p")
    ]
    yield None, "\n".join(paragraphs)


def read_text(data, extension):
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    text = data.decode(encoding)
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError("The document contains too much text.")
    if extension == ".csv":
        rows = csv.reader(io.StringIO(text), strict=True)
        headers = next(rows, [])
        text = "\n".join(
            " | ".join(f"{header}: {value}" for header, value in zip(headers, row))
            if len(row) == len(headers) else " | ".join(row)
            for row in rows
        )
        if not text:
            text = " | ".join(headers)
    yield None, text


def parse(data, extension, overlap=OVERLAP_CHARS):
    if extension == ".pdf":
        parts = read_pdf(data)
    elif extension == ".docx":
        parts = read_docx(data)
    else:
        parts = read_text(data, extension)

    pages = 0
    chunks = []
    total_chars = 0
    for page, text in parts:
        pages += 1
        text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
        # Keep visible PDF column gaps. They help distinguish tables from prose.
        if page is None:
            text = re.sub(r"[^\S\n]+", " ", text)
        else:
            text = re.sub(r"[^\S\n]{2,}|\t", "  ", text)
        text = re.sub(r"\n(?: *\n){2,}", "\n\n", text)
        total_chars += len(text)
        if total_chars > MAX_TEXT_CHARS:
            raise ValueError("The document contains too much text.")
        text = text.strip()
        for start, end in chunk_ranges(text, overlap):
            if len(chunks) >= MAX_CHUNKS:
                raise ValueError(f"The document exceeds the {MAX_CHUNKS}-passage limit.")
            chunks.append({"position": len(chunks), "page": page, "page_offset": start, "content": text[start:end]})
    if not chunks:
        raise ValueError("No text could be extracted. Scanned PDFs need a text layer.")
    return {"pages": pages, "chunks": chunks}


def main():
    if sys.platform.startswith("linux"):
        import resource

        memory = 160 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CPU, (4, 5))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        data = sys.stdin.buffer.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise ValueError("File is too large.")
        result = parse(data, sys.argv[1])
    except (UnicodeError, zipfile.BadZipFile, KeyError, ElementTree.ParseError, csv.Error):
        result = {"error": "The file could not be read as the selected format."}
    except ValueError as exc:
        result = {"error": str(exc)}
    except Exception:
        result = {"error": "The file could not be parsed within the demo limits."}
    sys.stdout.write(json.dumps(result))


if __name__ == "__main__":
    main()
