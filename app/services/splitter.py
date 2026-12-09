"""文本切分。

策略（对应 FastGPT 的「分段」环节，只保留最实用的一种）：
1. 先按段落 / 标题切成块
2. 块太短就合并相邻块；太长就按句子边界再切
3. 相邻块之间保留 overlap 字符的上下文重叠，避免语义被截断
"""

from __future__ import annotations

import re

_SENT_END = re.compile(r"(?<=[。！？!?；;\.\!\?])\s*|\n")
_PARA_SPLIT = re.compile(r"\n\s*\n")


def _split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENT_END.split(text) if p and p.strip()]
    return parts or [text]


def _hard_split(text: str, size: int) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


def _pack(sentences: list[str], size: int) -> list[str]:
    """把句子贪心装进不超过 size 的块。"""
    chunks: list[str] = []
    buf = ""
    for s in sentences:
        if len(s) > size:  # 单句超长，先硬切
            if buf:
                chunks.append(buf)
                buf = ""
            chunks.extend(_hard_split(s, size))
            continue
        if len(buf) + len(s) + 1 <= size:
            buf = f"{buf}\n{s}" if buf else s
        else:
            if buf:
                chunks.append(buf)
            buf = s
    if buf:
        chunks.append(buf)
    return chunks


def _tail(text: str, n: int) -> str:
    """取末尾 n 个字符作为重叠，并对齐到句子边界，避免从半个词开始。"""
    if n <= 0 or not text:
        return ""
    if len(text) <= n:
        return text
    tail = text[-n:]
    for sep in ("。", "！", "？", "；", "\n", ". ", "! ", "? "):
        idx = tail.find(sep)
        if 0 <= idx < len(tail) * 0.6:
            return tail[idx + len(sep) :].lstrip()
    return tail


def split_text(
    text: str,
    size: int = 500,
    overlap: int = 80,
    min_size: int = 30,
) -> list[str]:
    text = text.strip()
    if not text:
        return []

    base: list[str] = []
    for para in _PARA_SPLIT.split(text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= size:
            base.append(para)
        else:
            base.extend(_pack(_split_sentences(para), size))

    # 合并过短的碎片，减少噪声块。
    # 短块向后并入下一块（标题通常很短，应该和它下面的正文待在一起），
    # 若已是最后一块则向前并入。
    merged: list[str] = []
    pending = ""
    for block in base:
        if pending:
            block = f"{pending}\n{block}"
            pending = ""
        if len(block) < min_size:
            pending = block
            continue
        merged.append(block)
    if pending:
        if merged:
            merged[-1] = f"{merged[-1]}\n{pending}"
        else:
            merged.append(pending)

    if overlap <= 0:
        return merged

    # 加入上下文重叠（重叠量随块长自适应，短块不至于被整段复制）
    result: list[str] = []
    prev = ""
    for block in merged:
        if prev:
            n = min(overlap, max(0, len(prev) // 3))
            tail = _tail(prev, n)
            result.append(f"{tail}\n{block}" if tail else block)
        else:
            result.append(block)
        prev = block
    return result
