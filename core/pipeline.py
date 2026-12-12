"""Pipeline：串联整个记忆整理流程。

逐 session 逐 batch 处理，每批抽完即写 index.json + 推进 cursor。
中断后重跑从断点继续，不丢已处理结果。

流程（每个 session 内）：
  read_messages(cursor) → 按 batch_size 分批
  每批：redactor → extractor → deduper/conflict → writer.write → save_cursor
  session 处理完 → evaluator 过期/降权
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from adapters.protocol import ChatLogAdapter, Message, SessionRef
from core.extractor import Extractor
from core.reader import IncrementalReader
from core.redactor import redact_messages
from core.deduper import apply_dedup
from core.conflict import mark_conflicts
from core.writer import Memory, MemoryWriter
from core.evaluator import expire_and_decay

log = logging.getLogger(__name__)


@dataclass
class RunResult:
    """一次 pipeline run 的统计。"""

    sessions_read: int = 0
    messages_read: int = 0
    batches_processed: int = 0
    items_extracted: int = 0
    items_after_dedup: int = 0
    conflicts: int = 0
    accepted: int = 0
    rejected_redaction: int = 0
    expired: int = 0
    decayed: int = 0
    errors: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        return (
            f"sessions={self.sessions_read} msgs={self.messages_read} "
            f"batches={self.batches_processed} "
            f"extracted={self.items_extracted} deduped={self.items_after_dedup} "
            f"conflicts={self.conflicts} accepted={self.accepted} "
            f"rejected={self.rejected_redaction} expired={self.expired} "
            f"decayed={self.decayed}"
        )


class DreamingPipeline:
    """记忆整理 pipeline。

    逐 session 逐 batch 处理。每批抽完立刻写 index.json + 推进 cursor。
    中断后重跑只处理未完成的 session/batch，已写的记忆不丢。
    """

    def __init__(
        self,
        adapter: ChatLogAdapter,
        extractor: Extractor,
        writer: MemoryWriter,
        redaction_patterns: list[str] | None = None,
    ):
        self.adapter = adapter
        self.reader = IncrementalReader(adapter)
        self.extractor = extractor
        self.writer = writer
        self.redaction_patterns = redaction_patterns

    def run(self) -> RunResult:
        """执行一轮增量整理。

        逐 session 处理：读增量消息 → 分批抽取 → 每批写 index.json + 推进 cursor。

        LLM 重试耗尽等致命错误会终止整个 run：已写入的 memory 保留，
        失败批次及后续 session 的 cursor 不推进，下次重跑从断点继续。
        """
        result = RunResult()

        sessions = self.adapter.list_sessions()
        if not sessions:
            log.info("no sessions found")
            return result

        aborted = False
        for session in sessions:
            try:
                self._process_session(session, result)
            except Exception as e:
                # _process_session 已经记了 error 并 log 过，这里只标记终止
                aborted = True
                log.error(
                    "pipeline aborted at session %s, remaining sessions skipped",
                    session.id,
                )
                break

        # 即使中途终止，也跑一次过期/降权（处理已写入的 memory）
        if not aborted:
            self._expire_decay(result)
        else:
            # 终止时也尝试渲染一次，把已写入的 memory 落到 markdown
            try:
                self.writer.render_markdown()
            except Exception:
                pass

        log.info("pipeline run: %s", result)
        if result.errors:
            log.warning("errors: %s", result.errors)
        return result

    def _process_session(self, session: SessionRef, result: RunResult) -> None:
        """处理单个 session：读增量消息，分批抽取，每批写 + 推进 cursor。

        LLM 调用失败（重试耗尽）会从 extractor 冒泡上来，这里捕获后
        终止整个 run——已写入的 memory 保留，但当前及后续批次不推进
        cursor，下次重跑从断点继续，不丢数据。
        """
        cursor = self.adapter.get_cursor(session)
        messages = self.adapter.read_messages(session, cursor)
        if not messages:
            return

        result.sessions_read += 1
        result.messages_read += len(messages)
        log.info(
            "session %s: %d new messages (cursor=%s)",
            session.id,
            len(messages),
            cursor,
        )

        # 输入层脱敏（整个 session 的消息一次性脱敏）
        clean = redact_messages(messages, self.redaction_patterns)

        # 逐批抽取 + 写入
        try:
            for batch_memories, batch_msgs in self.extractor.extract_iter(clean):
                result.batches_processed += 1
                result.items_extracted += len(batch_memories)

                if batch_memories:
                    self._write_batch(batch_memories, result)

                # 每批处理完推进 cursor（用这批最后一条消息的 seq）
                self._advance_cursor(session, batch_msgs)
        except Exception as e:
            # LLM 重试耗尽等不可恢复错误：记录错误，终止整个 run。
            # 不推进当前批次的 cursor，下次重跑会重新处理这批消息。
            result.errors.append(f"session {session.id} aborted: {e}")
            log.error(
                "session %s aborted at batch %d, cursor NOT advanced: %s",
                session.id,
                result.batches_processed,
                e,
            )
            raise

        # session 处理完，渲染一次 memory.md
        self.writer.render_markdown()

    def _write_batch(self, memories: list[Memory], result: RunResult) -> None:
        """写入一批 memory：去重 + 冲突检测 + 写 index.json。"""
        # 加载当前已有库（每批重新加载，确保去重基于最新状态）
        existing_dict = self.writer.load_index()
        existing_list = list(existing_dict.values())

        to_write, conflicts = apply_dedup(memories, existing_list)
        result.items_after_dedup += len(to_write)
        result.conflicts += len(conflicts)

        # 冲突标记
        pending = mark_conflicts(conflicts, existing_dict)

        # 写入（含输出层脱敏兜底）
        all_to_write = pending + to_write
        if all_to_write:
            accepted, rejected = self.writer.write(all_to_write)
            result.accepted += accepted
            result.rejected_redaction += rejected

        # 冲突中被 supersede 的旧条目写回
        if conflicts:
            self.writer.save_index(existing_dict)

    def _advance_cursor(self, session: SessionRef, batch_msgs: list[Message]) -> None:
        """用这批消息的最后一条推进 cursor。"""
        if not batch_msgs:
            return
        last = batch_msgs[-1]
        if last.metadata and "seq" in last.metadata:
            new_cursor = str(last.metadata["seq"])
        else:
            new_cursor = f"{last.timestamp}|{last.id}"
        self.adapter.save_cursor(session, new_cursor)

    def _expire_decay(self, result: RunResult) -> None:
        """过期/降权扫描。"""
        try:
            memories = self.writer.load_index()
            changed = expire_and_decay(memories)
            if changed:
                result.expired = sum(1 for m in changed if m.status == "expired")
                result.decayed = sum(
                    1 for m in changed if m.status == "active" and m.importance < 1.0
                )
                self.writer.save_index(memories)
                self.writer.render_markdown()
        except Exception as e:
            result.errors.append(f"expire_decay: {e}")
            log.warning("expire_decay failed: %s", e)
