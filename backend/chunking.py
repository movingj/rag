"""按句子边界切分，支持重叠，避免把表格行切断。"""

import re

_SENTENCE_SEP = re.compile(r"(?<=[。！？；.!?;\n])")


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 50) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    pieces = [p for p in _SENTENCE_SEP.split(text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        while len(piece) > chunk_size:
            if current:
                chunks.append(current)
                current = current[-overlap:] if overlap else ""
            head, piece = piece[:chunk_size], piece[chunk_size:]
            chunks.append(head)
        if len(current) + len(piece) <= chunk_size:
            current += piece
        else:
            chunks.append(current)
            current = (current[-overlap:] if overlap else "") + piece
    if current.strip():
        chunks.append(current)
    return [c for c in chunks if c.strip()]
