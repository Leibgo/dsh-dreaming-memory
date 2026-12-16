"""检索 top-k / hybrid 测试。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from core.retriever import retrieve, retrieve_scored
from core.injector import inject
from core.writer import Memory
from core.embedding_client import MockEmbedder
from core.vector_index import VectorIndex
from core.bm25_index import BM25Index
from core.index_sync import IndexSync


def _mem(
    mid: str,
    importance: float,
    type_: str = "fact",
    status: str = "active",
    content: str | None = None,
    updated_at: str = "",
) -> Memory:
    return Memory(
        id=mid,
        type=type_,
        content=content or f"content-{mid}",
        source_refs=["s:m"],
        confidence=0.8,
        importance=importance,
        status=status,
        updated_at=updated_at or datetime.now(timezone.utc).isoformat(),
        created_at=updated_at or datetime.now(timezone.utc).isoformat(),
    )


def test_top_k_limit():
    mems = [_mem(f"m{i}", 0.1 * i) for i in range(1, 11)]
    out = retrieve(mems, top_k=3)
    assert len(out) == 3
    assert out[0].importance >= out[1].importance >= out[2].importance
    assert out[0].id == "m10"


def test_type_filter():
    mems = [
        _mem("m1", 0.9, "user_preference"),
        _mem("m2", 0.8, "fact"),
        _mem("m3", 0.7, "project_convention"),
    ]
    out = retrieve(mems, top_k=8, types=["user_preference", "project_convention"])
    assert len(out) == 2
    assert {m.id for m in out} == {"m1", "m3"}


def test_only_active():
    mems = [
        _mem("m1", 0.9, status="active"),
        _mem("m2", 0.9, status="pending_confirmation"),
        _mem("m3", 0.9, status="expired"),
        _mem("m4", 0.9, status="superseded"),
    ]
    out = retrieve(mems, top_k=8)
    assert len(out) == 1
    assert out[0].id == "m1"


def test_min_importance_filter():
    mems = [_mem(f"m{i}", 0.1 * i) for i in range(1, 6)]
    out = retrieve(mems, top_k=10, min_importance=0.3)
    assert all(m.importance >= 0.3 for m in out)


def test_inject_returns_string():
    mems = [_mem("m1", 0.9, "user_preference")]
    s = inject(mems, top_k=8, types=["user_preference"])
    assert isinstance(s, str)
    assert "content-m1" in s


def test_inject_empty_returns_empty():
    s = inject([], top_k=8)
    assert s == ""


def test_no_query_falls_back_to_importance():
    mems = [
        _mem("high", 0.95, content="完全无关的高分记忆"),
        _mem("low", 0.2, content="用户喜欢深色主题"),
    ]
    out = retrieve(
        mems,
        top_k=1,
        query=None,
        retrieve_cfg={"mode": "hybrid"},
    )
    assert out[0].id == "high"


def test_hybrid_semantic_beats_importance(tmp_path: Path):
    """语义相关低 importance 应压过高 importance 无关项。"""
    mems = [
        _mem("noise", 0.99, content="明天开会讨论季度预算"),
        _mem("pref", 0.3, content="用户喜欢深色主题和紧凑布局"),
    ]
    embedder = MockEmbedder(dim=32)
    sync = IndexSync(tmp_path, embedder=embedder)
    sync.rebuild(mems)
    vec = VectorIndex(tmp_path / "embeddings.npz").load()
    bm25 = BM25Index(tmp_path / "bm25.json").load()

    out = retrieve(
        mems,
        top_k=1,
        query="界面主题偏好是什么",
        vector_index=vec,
        bm25_index=bm25,
        embedder=embedder,
        retrieve_cfg={
            "mode": "hybrid",
            "weights": {
                "semantic": 0.7,
                "bm25": 0.1,
                "importance": 0.1,
                "recency": 0.1,
            },
        },
    )
    assert out[0].id == "pref"


def test_bm25_exact_token_hit(tmp_path: Path):
    """BM25 应命中精确实体/编号。"""
    mems = [
        _mem("a", 0.9, content="用户喜欢简洁风格"),
        _mem("b", 0.2, content="项目编号 PROJ-8842 使用内部网关"),
    ]
    embedder = MockEmbedder(dim=32)
    sync = IndexSync(tmp_path, embedder=embedder)
    sync.rebuild(mems)
    vec = VectorIndex(tmp_path / "embeddings.npz").load()
    bm25 = BM25Index(tmp_path / "bm25.json").load()

    out = retrieve(
        mems,
        top_k=1,
        query="PROJ-8842",
        vector_index=vec,
        bm25_index=bm25,
        embedder=embedder,
        retrieve_cfg={
            "mode": "hybrid",
            "weights": {
                "semantic": 0.1,
                "bm25": 0.7,
                "importance": 0.1,
                "recency": 0.1,
            },
        },
    )
    assert out[0].id == "b"


def test_embedder_failure_falls_back(tmp_path: Path):
    """embedder 抛错且无 BM25 命中时回退 importance。"""

    class BoomEmbedder:
        model = "boom"

        def embed_query(self, text: str):
            raise RuntimeError("embedding down")

        def embed_documents(self, texts):
            raise RuntimeError("embedding down")

    mems = [
        _mem("high", 0.9, content="alpha"),
        _mem("low", 0.1, content="beta"),
    ]
    # 空索引：无向量无 BM25 文档 → 双通道皆空 → importance
    vec = VectorIndex(tmp_path / "embeddings.npz")
    bm25 = BM25Index(tmp_path / "bm25.json")
    out = retrieve(
        mems,
        top_k=1,
        query="anything",
        vector_index=vec,
        bm25_index=bm25,
        embedder=BoomEmbedder(),
        retrieve_cfg={"mode": "hybrid"},
    )
    assert out[0].id == "high"


def test_weight_normalization_without_semantic(tmp_path: Path):
    """无语义通道时权重归一，BM25 仍可召回。"""
    mems = [
        _mem("a", 0.95, content="天气很好"),
        _mem("b", 0.1, content="记住 API_KEY_ROTATE_POLICY_V3"),
    ]
    bm25 = BM25Index(tmp_path / "bm25.json")
    bm25.rebuild({m.id: m.content for m in mems})
    bm25.save()
    vec = VectorIndex(tmp_path / "embeddings.npz")  # empty

    scored = retrieve_scored(
        mems,
        top_k=1,
        query="API_KEY_ROTATE_POLICY_V3",
        vector_index=vec,
        bm25_index=bm25,
        embedder=None,
        retrieve_cfg={
            "mode": "hybrid",
            "weights": {
                "semantic": 0.45,
                "bm25": 0.25,
                "importance": 0.2,
                "recency": 0.1,
            },
        },
    )
    assert scored[0][0].id == "b"


def test_inject_with_scores(tmp_path: Path):
    mems = [_mem("m1", 0.8, content="用户偏好 Python")]
    embedder = MockEmbedder()
    sync = IndexSync(tmp_path, embedder=embedder)
    sync.rebuild(mems)
    vec, bm25 = (
        VectorIndex(tmp_path / "embeddings.npz").load(),
        BM25Index(tmp_path / "bm25.json").load(),
    )
    s = inject(
        mems,
        top_k=1,
        query="Python",
        vector_index=vec,
        bm25_index=bm25,
        embedder=embedder,
        retrieve_cfg={"mode": "hybrid", "show_scores": True},
    )
    assert "score=" in s
    assert "用户偏好 Python" in s


def test_index_sync_incremental(tmp_path: Path):
    embedder = MockEmbedder()
    sync = IndexSync(tmp_path, embedder=embedder)
    m1 = _mem("m1", 0.5, content="第一版内容")
    sync.sync([m1])
    vec = VectorIndex(tmp_path / "embeddings.npz").load()
    assert vec.size == 1
    h1 = vec.hash_map()["m1"]

    # 未变更 → 不重 embed（hash 不变）
    sync.sync([m1])
    vec = VectorIndex(tmp_path / "embeddings.npz").load()
    assert vec.hash_map()["m1"] == h1

    # content 变更 → hash 变
    m1b = _mem("m1", 0.5, content="第二版内容已更新")
    sync.sync([m1b])
    vec = VectorIndex(tmp_path / "embeddings.npz").load()
    assert vec.hash_map()["m1"] != h1

    # expired 剔除
    m1c = _mem("m1", 0.5, content="第二版内容已更新", status="expired")
    sync.sync([m1c])
    vec = VectorIndex(tmp_path / "embeddings.npz").load()
    assert vec.size == 0
