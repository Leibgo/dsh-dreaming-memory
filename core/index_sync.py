"""派生检索索引同步：index.json → embeddings.npz + bm25.json。

失败只打日志，不阻断巩固流程；可用 rebuild-index 恢复。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Sequence

from core.bm25_index import BM25Index, active_docs
from core.vector_index import VectorIndex, content_hash
from core.writer import Memory

log = logging.getLogger(__name__)


class IndexSync:
    """同步向量 + BM25 派生索引。"""

    def __init__(self, store_path: str | Path, embedder=None):
        self.store_path = Path(store_path)
        self.embedder = embedder
        self.vector_path = self.store_path / "embeddings.npz"
        self.bm25_path = self.store_path / "bm25.json"

    def sync(self, memories: Sequence[Memory]) -> None:
        """增量同步：BM25 全量重建；向量只 embed content 变更的 active 条目。"""
        try:
            self._sync_bm25(memories)
        except Exception as e:
            log.warning("BM25 index sync failed: %s", e)
        try:
            self._sync_vectors(memories)
        except Exception as e:
            log.warning("vector index sync failed: %s", e)

    def rebuild(self, memories: Sequence[Memory]) -> None:
        """全量重建两个派生索引。"""
        self._sync_bm25(memories)
        # 强制重 embed：清空向量索引后再 sync
        vec = VectorIndex(self.vector_path)
        vec.clear()
        vec.save()
        self._sync_vectors(memories)

    def _sync_bm25(self, memories: Sequence[Memory]) -> None:
        docs = active_docs(memories)
        idx = BM25Index(self.bm25_path)
        idx.rebuild(docs)
        idx.save()
        log.info("BM25 index synced: %d docs → %s", idx.n_docs, self.bm25_path)

    def _sync_vectors(self, memories: Sequence[Memory]) -> None:
        if self.embedder is None:
            log.debug("no embedder configured, skip vector index sync")
            return

        active = [m for m in memories if m.status == "active"]
        active_ids = {m.id for m in active}
        wanted_hashes = {m.id: content_hash(m.content) for m in active}

        idx = VectorIndex(self.vector_path).load()
        # 剔除非 active / 已删除
        drop = set(idx.ids) - active_ids
        if drop:
            idx.remove_ids(drop)

        # 需要（重新）embedding 的：新 id 或 content hash 变了，或 model 变了
        existing = idx.hash_map()
        model = getattr(self.embedder, "model", "") or ""
        model_changed = bool(idx.model) and idx.model != model and idx.size > 0
        to_embed: list[Memory] = []
        for m in active:
            if model_changed or existing.get(m.id) != wanted_hashes[m.id]:
                to_embed.append(m)

        if to_embed:
            texts = [m.content for m in to_embed]
            vectors = self.embedder.embed_documents(texts)
            idx.upsert_batch(
                ids=[m.id for m in to_embed],
                vectors=vectors,
                hashes=[wanted_hashes[m.id] for m in to_embed],
                model=model,
            )
            log.info(
                "vector index upserted %d embeddings (model=%s)",
                len(to_embed),
                model,
            )
        idx.save()
        log.info("vector index synced: %d vectors → %s", idx.size, self.vector_path)


def load_indexes(store_path: str | Path) -> tuple[VectorIndex, BM25Index]:
    """加载派生索引（可能为空）。"""
    store = Path(store_path)
    vec = VectorIndex(store / "embeddings.npz").load()
    bm25 = BM25Index(store / "bm25.json").load()
    return vec, bm25
