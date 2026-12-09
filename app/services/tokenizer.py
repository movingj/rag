"""分词工具：英文按词、中文按字符 bigram。

不引入 jieba，保证零额外依赖，同时中文召回效果够用。
向量化与 BM25 共用同一套 token，保证两路检索口径一致。
"""

from __future__ import annotations

import re

_ASCII_WORD = re.compile(r"[a-zA-Z0-9_]+")
_CJK = re.compile(r"[\u4e00-\u9fff]+")
_PUNCT = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)

STOPWORDS = {
    "的", "了", "是", "在", "和", "与", "也", "就", "都", "而", "及", "或",
    "一个", "我们", "你们", "他们", "这个", "那个", "什么", "怎么", "如何",
    "the", "a", "an", "of", "to", "in", "is", "are", "and", "or", "for",
    "on", "at", "by", "with", "as", "be", "this", "that", "it",
}


def normalize(text: str) -> str:
    return _PUNCT.sub(" ", text.lower())


def tokenize(text: str) -> list[str]:
    """返回 token 列表（保留重复，供 TF/BM25 统计）。"""
    text = normalize(text)
    tokens: list[str] = []

    for w in _ASCII_WORD.findall(text):
        if w not in STOPWORDS:
            tokens.append(w)

    for seg in _CJK.findall(text):
        if len(seg) == 1:
            continue
        # 字符 bigram 为主
        for i in range(len(seg) - 1):
            bigram = seg[i : i + 2]
            if bigram not in STOPWORDS:
                tokens.append(bigram)
    return tokens
