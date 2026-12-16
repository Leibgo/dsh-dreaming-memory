"""BM25 派生索引：store/bm25.json。

纯 Python 实现，无 jieba；中英文简易分词。
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from pathlib import Path
from typing import Iterable

log = logging.getLogger(__name__)

# 英文/数字 token + 连续中文按字切（简易、无额外依赖）
_TOKEN_RE = re.compile(
    r"[A-Za-z0-9_]+|[\u4e00-\u9fff]",
    re.UNICODE,
)


def tokenize(text: str) -> list[str]:
    """简易分词：英文/数字整词，中文按字。"""
    if not text:
        return []
    return [t.lower() for t in _TOKEN_RE.findall(text)]


class BM25Index:
    """Okapi BM25 索引，落盘为 bm25.json。"""

    def __init__(self, path: str | Path, k1: float = 1.5, b: float = 0.75):
        self.path = Path(path)
        self.k1 = k1
        self.b = b
        self.ids: list[str] = []
        self.doc_tokens: dict[str, list[str]] = {}
        self.doc_len: dict[str, int] = {}
        self.df: dict[str, int] = {}
        self.avgdl: float = 0.0
        self.n_docs: int = 0

    def load(self) -> "BM25Index":
        if not self.path.exists():
            return self
        try:
            with self.path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            self.ids = list(data.get("ids", []))
            self.doc_tokens = {k: list(v) for k, v in data.get("doc_tokens", {}).items()}
            self.doc_len = {k: int(v) for k, v in data.get("doc_len", {}).items()}
            self.df = {k: int(v) for k, v in data.get("df", {}).items()}
            self.avgdl = float(data.get("avgdl", 0.0))
            self.n_docs = int(data.get("n_docs", len(self.ids)))
            self.k1 = float(data.get("k1", self.k1))
            self.b = float(data.get("b", self.b))
        except Exception as e:
            log.warning("failed to load BM25 index %s: %s", self.path, e)
            self.clear()
        return self

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "ids": self.ids,
            "doc_tokens": self.doc_tokens,
            "doc_len": self.doc_len,
            "df": self.df,
            "avgdl": self.avgdl,
            "n_docs": self.n_docs,
            "k1": self.k1,
            "b": self.b,
        }
        with self.path.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)

    def clear(self) -> None:
        self.ids = []
        self.doc_tokens = {}
        self.doc_len = {}
        self.df = {}
        self.avgdl = 0.0
        self.n_docs = 0

    def rebuild(self, docs: dict[str, str]) -> None:
        """从 id→content 全量重建。"""
        self.clear()
        if not docs:
            return
        df: Counter[str] = Counter()
        for mid, content in docs.items():
            toks = tokenize(content)
            self.doc_tokens[mid] = toks
            self.doc_len[mid] = len(toks)
            for t in set(toks):
                df[t] += 1
            self.ids.append(mid)
        self.df = dict(df)
        self.n_docs = len(self.ids)
        total_len = sum(self.doc_len.values())
        self.avgdl = total_len / self.n_docs if self.n_docs else 0.0

    def search(
        self,
        query: str,
        top_n: int = 20,
        allowed_ids: set[str] | None = None,
    ) -> list[tuple[str, float]]:
        """BM25 打分 top-n。"""
        q_toks = tokenize(query)
        if not q_toks or self.n_docs == 0 or top_n <= 0:
            return []
        q_tf = Counter(q_toks)
        scores: list[tuple[str, float]] = []
        for mid in self.ids:
            if allowed_ids is not None and mid not in allowed_ids:
                continue
            score = self._score_doc(mid, q_tf)
            if score > 0:
                scores.append((mid, score))
        scores.sort(key=lambda x: -x[1])
        return scores[:top_n]

    def _score_doc(self, mid: str, q_tf: Counter[str]) -> float:
        toks = self.doc_tokens.get(mid) or []
        if not toks:
            return 0.0
        tf = Counter(toks)
        dl = self.doc_len.get(mid, len(toks))
        score = 0.0
        avgdl = self.avgdl or 1.0
        for term, qf in q_tf.items():
            if term not in tf:
                continue
            df = self.df.get(term, 0)
            # idf with +0.5 smoothing
            idf = math.log(1.0 + (self.n_docs - df + 0.5) / (df + 0.5))
            freq = tf[term]
            denom = freq + self.k1 * (1.0 - self.b + self.b * dl / avgdl)
            score += idf * (freq * (self.k1 + 1.0) / denom) * qf
        return score


def active_docs(memories: Iterable) -> dict[str, str]:
    """从 Memory 列表提取 active id→content。"""
    out: dict[str, str] = {}
    for m in memories:
        if getattr(m, "status", None) == "active":
            out[m.id] = m.content
    return out
