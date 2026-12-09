"""文档解析：把各种格式统一成纯文本。

FastGPT 里这是「数据导入 -> 文本提取」环节，这里只保留最常用的几种格式。
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _parse_pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:  # 单页失败不影响整体
            continue
    return "\n\n".join(pages)


def _parse_docx(data: bytes) -> str:
    from docx import Document as DocxDocument

    doc = DocxDocument(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _parse_html(data: bytes) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(data, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return soup.get_text("\n")


def _parse_csv(data: bytes) -> str:
    text = data.decode("utf-8", errors="ignore")
    reader = csv.reader(io.StringIO(text))
    rows = [" | ".join(cell.strip() for cell in row) for row in reader]
    return "\n".join(r for r in rows if r.strip(" |"))


def _parse_markdown(data: bytes) -> str:
    text = data.decode("utf-8", errors="ignore")
    # 去掉代码块围栏标记，保留内容
    text = re.sub(r"```[\w-]*\n", "", text)
    return text


_PARSERS = {
    "pdf": _parse_pdf,
    "docx": _parse_docx,
    "html": _parse_html,
    "htm": _parse_html,
    "csv": _parse_csv,
    "md": _parse_markdown,
    "markdown": _parse_markdown,
    "txt": lambda d: d.decode("utf-8", errors="ignore"),
    "json": lambda d: d.decode("utf-8", errors="ignore"),
    "log": lambda d: d.decode("utf-8", errors="ignore"),
}


SUPPORTED_EXT = frozenset(_PARSERS.keys())


def guess_type(filename: str) -> str:
    return Path(filename).suffix.lower().lstrip(".") or "txt"


def parse(filename: str, data: bytes) -> str:
    """按扩展名解析文件，返回清洗后的纯文本。"""
    ext = guess_type(filename)
    parser = _PARSERS.get(ext)
    if parser is None:
        # 未知格式：按文本尽力而为
        return _clean(data.decode("utf-8", errors="ignore"))
    return _clean(parser(data))
