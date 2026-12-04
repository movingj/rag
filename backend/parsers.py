"""文档解析：PDF（含扫描件 OCR）、DOCX、TXT/MD。"""

import importlib.util
import io

_ocr_engine = None


def ocr_available() -> bool:
    return importlib.util.find_spec("rapidocr_onnxruntime") is not None


def _get_ocr():
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR

        _ocr_engine = RapidOCR()
    return _ocr_engine


def _ocr_pdf_pages(data: bytes, page_numbers: list[int]) -> dict[int, str]:
    import numpy as np
    import pypdfium2 as pdfium

    ocr = _get_ocr()
    results: dict[int, str] = {}
    pdf = pdfium.PdfDocument(data)
    for page_no in page_numbers:
        image = pdf[page_no - 1].render(scale=2.0).to_pil()
        result, _ = ocr(np.array(image))
        if result:
            results[page_no] = "\n".join(line[1] for line in result)
    return results


def _table_to_text(rows: list[list]) -> str:
    lines = []
    for row in rows:
        cells = [str(c).replace("\n", " ").strip() if c is not None else "" for c in row]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def parse_pdf(data: bytes) -> str:
    import pdfplumber

    parts: list[str] = []
    ocr_pages: list[int] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            if text.strip():
                parts.append(text)
            elif ocr_available():
                ocr_pages.append(page_no)
            for table in page.extract_tables():
                table_text = _table_to_text(table)
                if table_text.strip():
                    parts.append(f"[第{page_no}页表格]\n{table_text}")

    if ocr_pages:
        for page_no, text in _ocr_pdf_pages(data, ocr_pages).items():
            if text.strip():
                parts.append(f"[第{page_no}页 OCR]\n{text}")
    return "\n\n".join(parts)


def parse_docx(data: bytes) -> str:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(data))
    parts: list[str] = []
    for child in doc.element.body.iterchildren():
        if child.tag.endswith("}p"):
            text = Paragraph(child, doc).text.strip()
            if text:
                parts.append(text)
        elif child.tag.endswith("}tbl"):
            rows = [[cell.text for cell in row.cells] for row in Table(child, doc).rows]
            table_text = _table_to_text(rows)
            if table_text.strip():
                parts.append(f"[表格]\n{table_text}")
    return "\n\n".join(parts)


def parse_text(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("gbk", errors="replace")


def parse_document(filename: str, data: bytes) -> str:
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext == "pdf":
        return parse_pdf(data)
    if ext == "docx":
        return parse_docx(data)
    if ext in ("txt", "md"):
        return parse_text(data)
    raise ValueError(f"不支持的文件格式 .{ext}；支持 PDF / DOCX / TXT / MD")
