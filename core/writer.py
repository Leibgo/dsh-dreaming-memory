"""Memory Writer：index.json 是唯一真相源，memory.md 是派生视图。

流程：
  extract → scorer → deduper/conflict → writer.write(memories)
    1. 输出层脱敏校验（validate_output），命中拒写记日志
    2. 合并进 index.json（按 id 去重，已有则更新）
    3. render_markdown() 重建 memory.md
    4. （可选）git add + commit
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Sequence

from core.redactor import OutputValidation, validate_output

log = logging.getLogger(__name__)


@dataclass
class Memory:
    """与 schemas/memory.schema.json 对齐的 dataclass。"""

    id: str
    type: str
    content: str
    source_refs: list[str]
    confidence: float
    importance: float
    status: str = "active"
    created_at: str = ""
    updated_at: str = ""
    expires_at: str | None = None
    conflicts_with: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    @staticmethod
    def now_iso() -> str:
        """本地时区的 ISO 时间字符串（带偏移，如 +08:00）。"""
        return datetime.now().astimezone().isoformat()

    def to_dict(self) -> dict:
        d = asdict(self)
        # 不输出空值字段保持 index.json 紧凑（可选）
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Memory":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


class MemoryWriter:
    """写 index.json + 渲染 memory.md。index.json 是真相源。"""

    def __init__(self, store_path: str):
        self.store_path = Path(store_path)
        self.index_file = self.store_path / "index.json"
        self.md_file = self.store_path / "memory.md"

    def load_index(self) -> dict[str, Memory]:
        """加载 index.json 为 {id: Memory}。"""
        if not self.index_file.exists():
            return {}
        with self.index_file.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return {m["id"]: Memory.from_dict(m) for m in data}

    def save_index(self, memories: dict[str, Memory]) -> None:
        """写 index.json（数组形式）。"""
        self.store_path.mkdir(parents=True, exist_ok=True)
        arr = [m.to_dict() for m in memories.values()]
        with self.index_file.open("w", encoding="utf-8") as f:
            json.dump(arr, f, ensure_ascii=False, indent=2)

    def write(self, new_memories: Sequence[Memory]) -> tuple[int, int]:
        """写入新记忆。返回 (accepted, rejected) 计数。

        输出层脱敏校验：命中密钥模式的条目拒写，记日志。
        已有 id 更新，新 id 插入。最后 render memory.md。
        """
        existing = self.load_index()
        accepted = 0
        rejected = 0
        now = Memory.now_iso()

        for m in new_memories:
            # 输出层兜底
            v: OutputValidation = validate_output(m.content, m.tags)
            if not v.ok:
                log.warning(
                    "reject memory id=%s type=%s: output redaction hits=%s",
                    m.id,
                    m.type,
                    [(h.pattern_name, h.matched[:20]) for h in v.hits],
                )
                rejected += 1
                continue

            if m.id in existing:
                # 更新：保留 created_at，更新 updated_at
                old = existing[m.id]
                m.created_at = old.created_at or now
                m.updated_at = now
            else:
                m.created_at = m.created_at or now
                m.updated_at = now
            existing[m.id] = m
            accepted += 1

        self.save_index(existing)
        self.render_markdown(existing)
        return (accepted, rejected)

    def render_markdown(self, memories: dict[str, Memory] | None = None) -> None:
        """从 index.json 渲染 memory.md 派生视图。按 type 分节。"""
        if memories is None:
            memories = self.load_index()

        by_type: dict[str, list[Memory]] = {}
        for m in sorted(memories.values(), key=lambda x: -x.importance):
            by_type.setdefault(m.type, []).append(m)

        lines = ["# Dreaming Memory", ""]
        lines.append("> 派生视图，由 index.json 渲染。直接改 index.json，勿手改本文件。")
        lines.append("")

        if not by_type:
            lines.append("_(空)_")
        else:
            for type_, items in sorted(by_type.items()):
                lines.append(f"## {type_}")
                lines.append("")
                for m in items:
                    lines.append(f"### {m.id}")
                    lines.append(f"- status: {m.status}")
                    lines.append(f"- importance: {m.importance:.2f}  confidence: {m.confidence:.2f}")
                    lines.append(f"- content: {m.content}")
                    if m.source_refs:
                        lines.append(f"- source: {', '.join(m.source_refs)}")
                    if m.conflicts_with:
                        lines.append(f"- conflicts_with: {', '.join(m.conflicts_with)}")
                    if m.tags:
                        lines.append(f"- tags: {', '.join(m.tags)}")
                    lines.append(f"- created: {m.created_at}  updated: {m.updated_at}")
                    if m.expires_at:
                        lines.append(f"- expires: {m.expires_at}")
                    lines.append("")

        self.store_path.mkdir(parents=True, exist_ok=True)
        self.md_file.write_text("\n".join(lines), encoding="utf-8")
