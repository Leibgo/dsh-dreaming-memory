"""向量派生索引：store/embeddings.npz。

index.json 是真相源；本文件只存 id → embedding，供语义召回。
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Sequence

import numpy as np

log = logging.getLogger(__name__)


def content_hash(text: str) -> str:
    """content 变更检测用的短 hash。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class VectorIndex:
    """轻量向量索引，落盘为 embeddings.npz。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.ids: list[str] = []
        self.vectors: np.ndarray | None = None  # (N, D) float32
        self.hashes: list[str] = []
        self.model: str = ""
        self.dim: int = 0

    @property
    def size(self) -> int:
        return len(self.ids)

    def load(self) -> "VectorIndex":
        if not self.path.exists():
            return self
        try:
            data = np.load(self.path, allow_pickle=False)
            self.ids = [str(x) for x in data["ids"].tolist()]
            self.vectors = np.asarray(data["vectors"], dtype=np.float32)
            self.hashes = [str(x) for x in data["hashes"].tolist()]
            self.model = str(data["model"].item()) if "model" in data else ""
            self.dim = int(data["dim"].item()) if "dim" in data else (
                int(self.vectors.shape[1]) if self.vectors is not None and self.vectors.ndim == 2 else 0
            )
            if self.vectors is not None and len(self.ids) != self.vectors.shape[0]:
                log.warning("vector index corrupt: ids/vectors length mismatch, resetting")
                self.clear()
        except Exception as e:
            log.warning("failed to load vector index %s: %s", self.path, e)
            self.clear()
        return self

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.ids or self.vectors is None:
            # 空索引：写空文件结构，便于下游判断
            np.savez(
                self.path,
                ids=np.array([], dtype=str),
                vectors=np.zeros((0, max(self.dim, 1)), dtype=np.float32),
                hashes=np.array([], dtype=str),
                model=np.array(self.model),
                dim=np.array(self.dim),
            )
            return
        np.savez(
            self.path,
            ids=np.array(self.ids, dtype=str),
            vectors=np.asarray(self.vectors, dtype=np.float32),
            hashes=np.array(self.hashes, dtype=str),
            model=np.array(self.model),
            dim=np.array(self.dim),
        )

    def clear(self) -> None:
        self.ids = []
        self.vectors = None
        self.hashes = []
        self.dim = 0

    def hash_map(self) -> dict[str, str]:
        return dict(zip(self.ids, self.hashes))

    def remove_ids(self, drop: set[str]) -> None:
        if not drop or not self.ids:
            return
        keep = [i for i, mid in enumerate(self.ids) if mid not in drop]
        if len(keep) == len(self.ids):
            return
        self.ids = [self.ids[i] for i in keep]
        self.hashes = [self.hashes[i] for i in keep]
        if self.vectors is not None:
            self.vectors = self.vectors[keep]

    def upsert_batch(
        self,
        ids: Sequence[str],
        vectors: Sequence[Sequence[float]],
        hashes: Sequence[str],
        model: str,
    ) -> None:
        """批量插入或更新。"""
        if not ids:
            return
        arr = np.asarray(vectors, dtype=np.float32)
        if arr.ndim != 2:
            raise ValueError("vectors must be 2-D")
        if arr.shape[0] != len(ids):
            raise ValueError("ids/vectors length mismatch")
        # L2 normalize rows
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms = np.maximum(norms, 1e-12)
        arr = arr / norms

        if self.vectors is None or self.size == 0:
            self.ids = list(ids)
            self.vectors = arr
            self.hashes = list(hashes)
            self.model = model
            self.dim = int(arr.shape[1])
            return

        if arr.shape[1] != self.dim:
            raise ValueError(
                f"embedding dim mismatch: got {arr.shape[1]}, index has {self.dim}"
            )

        id_to_pos = {mid: i for i, mid in enumerate(self.ids)}
        new_ids: list[str] = []
        new_vecs: list[np.ndarray] = []
        new_hashes: list[str] = []
        for mid, vec, h in zip(ids, arr, hashes):
            if mid in id_to_pos:
                pos = id_to_pos[mid]
                self.vectors[pos] = vec
                self.hashes[pos] = h
            else:
                new_ids.append(mid)
                new_vecs.append(vec)
                new_hashes.append(h)
        if new_ids:
            self.ids.extend(new_ids)
            self.hashes.extend(new_hashes)
            self.vectors = np.vstack([self.vectors, np.stack(new_vecs)])
        self.model = model

    def search(
        self,
        query_vec: Sequence[float],
        top_n: int = 20,
        allowed_ids: set[str] | None = None,
    ) -> list[tuple[str, float]]:
        """余弦相似度 top-n（向量已 L2 归一化，点积即余弦）。"""
        if self.vectors is None or self.size == 0 or top_n <= 0:
            return []
        q = np.asarray(query_vec, dtype=np.float32).reshape(-1)
        if q.shape[0] != self.dim:
            raise ValueError(
                f"query dim {q.shape[0]} != index dim {self.dim}"
            )
        qn = np.linalg.norm(q)
        if qn > 0:
            q = q / qn
        scores = self.vectors @ q  # (N,)
        results: list[tuple[str, float]] = []
        for i, mid in enumerate(self.ids):
            if allowed_ids is not None and mid not in allowed_ids:
                continue
            results.append((mid, float(scores[i])))
        results.sort(key=lambda x: -x[1])
        return results[:top_n]
