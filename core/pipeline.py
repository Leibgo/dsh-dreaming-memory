"""Pipeline：串联整个记忆整理流程。

逐 session 逐 batch 处理，每批抽完即写 index.json + 推进 cursor。
中断后重跑从断点继续，不丢已处理结果。

流程（每个 session 内）：
  read_messages(cursor) → 按 batch_size 分批
  每批：redactor → extractor → deduper/conflict → writer.write → save_cursor
  session 处理完 → evaluator 过期/降权

运行安全：
  - 中断信号：已完成批次先推进 cursor，再在批次边界检查 InterruptSignal，触发后停。
  - 预算熔断：已完成批次先推进 cursor，再检查 BudgetTracker，费用/请求次数超阈值即停。
  - 审计日志：run 开始创建记录，结束写入 audit.jsonl。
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
from core.interrupt import InterruptSignal
from core.budget import BudgetTracker
from core.audit import AuditLogger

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

    # 运行安全统计
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: float = 0.0
    aborted_reason: str | None = None  # 中断/熔断原因，None 表示正常完成

    @property
    def success(self) -> bool:
        """无 errors 且未被中断即成功。"""
        return not self.errors and self.aborted_reason is None

    def __str__(self) -> str:
        base = (
            f"sessions={self.sessions_read} msgs={self.messages_read} "
            f"batches={self.batches_processed} "
            f"extracted={self.items_extracted} deduped={self.items_after_dedup} "
            f"conflicts={self.conflicts} accepted={self.accepted} "
            f"rejected={self.rejected_redaction} expired={self.expired} "
            f"decayed={self.decayed}"
        )
        if self.llm_calls or self.total_tokens:
            base += (
                f" llm_calls={self.llm_calls} "
                f"tokens={self.total_tokens}(in={self.prompt_tokens}/out={self.completion_tokens}) "
                f"cost=${self.cost:.4f}"
            )
        if self.aborted_reason:
            base += f" aborted={self.aborted_reason}"
        return base


class DreamingPipeline:
    """记忆整理 pipeline。

    逐 session 逐 batch 处理。每批抽完立刻写 index.json + 推进 cursor。
    中断后重跑只处理未完成的 session/batch，已写的记忆不丢。

    运行安全：已完成批次先推进 cursor，再检查中断信号 + 预算熔断，触发后停止后续批次。
    """

    def __init__(
        self,
        adapter: ChatLogAdapter,
        extractor: Extractor,
        writer: MemoryWriter,
        redaction_patterns: list[str] | None = None,
        interrupt: InterruptSignal | None = None,
        budget: BudgetTracker | None = None,
        audit: AuditLogger | None = None,
        index_sync=None,
    ):
        self.adapter = adapter
        self.reader = IncrementalReader(adapter)
        self.extractor = extractor
        self.writer = writer
        self.redaction_patterns = redaction_patterns
        self.interrupt = interrupt
        self.budget = budget
        self.audit = audit
        self.index_sync = index_sync
        # 记录上一批结束时 extractor 的累计值，用于算增量同步给 budget tracker
        self._last_usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        self._last_call_count: int = 0

    def run(self) -> RunResult:
        """执行一轮增量整理。

        逐 session 处理：读增量消息 → 分批抽取 → 每批写 index.json + 推进 cursor。

        中断信号或预算熔断触发后，已完成批次的 memory 和 cursor 都保留，
        后续未处理的批次不推进 cursor。
        LLM 重试耗尽等致命错误终止整个 run，下次重跑从断点继续。
        """
        result = RunResult()

        # run 开始：清中断信号、重置 extractor usage、创建审计记录
        if self.interrupt:
            self.interrupt.clear()
        self.extractor.reset_usage()
        self._last_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        self._last_call_count = 0
        audit_record = self.audit.create_record() if self.audit else None

        sessions = self.adapter.list_sessions()
        if not sessions:
            log.info("no sessions found")
            self._finalize_audit(result, audit_record)
            return result

        aborted = False
        for session in sessions:
            # 批次边界先检查中断信号（session 之间也查一次）
            if self.interrupt and self.interrupt.check():
                reason = self.interrupt.reason()
                result.aborted_reason = f"interrupted: {reason}"
                log.warning("pipeline interrupted by signal before session %s", session.id)
                aborted = True
                break

            # 检查预算熔断
            if self.budget:
                tripped, trip_reason = self.budget.check()
                if tripped:
                    result.aborted_reason = trip_reason
                    log.warning("pipeline tripped by budget: %s", trip_reason)
                    aborted = True
                    break

            try:
                self._process_session(session, result)
            except _AbortRun as e:
                # 中断/熔断：标记原因，终止，不推进后续 session
                result.aborted_reason = e.reason
                aborted = True
                log.warning("pipeline aborted in session %s: %s", session.id, e.reason)
                break
            except Exception as e:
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

        # 派生检索索引同步（失败不阻断）
        self._sync_retrieval_indexes()

        # 汇总 token / 费用统计
        self._collect_usage(result)

        log.info("pipeline run: %s", result)
        if result.errors:
            log.warning("errors: %s", result.errors)

        self._finalize_audit(result, audit_record)
        return result

    def _process_session(self, session: SessionRef, result: RunResult) -> None:
        """处理单个 session：读增量消息，分批抽取，每批写 + 推进 cursor。

        每批写完先推进 cursor，再在批次边界检查中断信号和预算熔断：
        - 中断/熔断：当前批次已提交，抛 _AbortRun 终止 run，后续批次不再处理。
        LLM 调用失败（重试耗尽）从 extractor 冒泡，此时未推进该批 cursor。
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

                # 累计这批的 token usage 到 budget tracker
                self._record_batch_usage()

                if batch_memories:
                    self._write_batch(batch_memories, result)

                # 这一批已经完整处理并写入，先推进 cursor。
                # 之后触发的停止只影响后续批次，不会再回退已提交的批次。
                self._advance_cursor(session, batch_msgs)

                # 批次边界检查中断信号
                if self.interrupt and self.interrupt.check():
                    reason = self.interrupt.reason()
                    raise _AbortRun(f"interrupted: {reason}")

                # 批次边界检查预算熔断
                if self.budget:
                    tripped, trip_reason = self.budget.check()
                    if tripped:
                        raise _AbortRun(trip_reason)
        except _AbortRun:
            raise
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

    def _sync_retrieval_indexes(self) -> None:
        """同步向量/BM25 派生索引；失败只打日志。"""
        if not self.index_sync:
            return
        try:
            memories = list(self.writer.load_index().values())
            self.index_sync.sync(memories)
        except Exception as e:
            log.warning("retrieval index sync failed: %s", e)

    def _record_batch_usage(self) -> None:
        """把这批 LLM 调用的 token usage 增量同步到 budget tracker。

        extractor 的 usage_accum 是本次 run 累计值，
        这里用和上一次记录时的差值算增量，feed 给 budget tracker。
        """
        if not self.budget:
            return
        cur = self.extractor.usage_accum
        cur_calls = self.extractor.call_count
        delta = {
            k: cur.get(k, 0) - self._last_usage.get(k, 0)
            for k in ("prompt_tokens", "completion_tokens", "total_tokens")
        }
        delta_calls = cur_calls - self._last_call_count
        if delta_calls > 0:
            for _ in range(delta_calls):
                self.budget.record(
                    prompt_tokens=delta["prompt_tokens"] // delta_calls if delta_calls else 0,
                    completion_tokens=delta["completion_tokens"] // delta_calls if delta_calls else 0,
                    total_tokens=delta["total_tokens"] // delta_calls if delta_calls else 0,
                )
        self._last_usage = dict(cur)
        self._last_call_count = cur_calls

    def _collect_usage(self, result: RunResult) -> None:
        """run 结束后从 extractor 和 budget tracker 汇总 token / 费用到 result。"""
        result.llm_calls = self.extractor.call_count
        result.prompt_tokens = self.extractor.usage_accum.get("prompt_tokens", 0)
        result.completion_tokens = self.extractor.usage_accum.get("completion_tokens", 0)
        result.total_tokens = self.extractor.usage_accum.get("total_tokens", 0)

        if self.budget:
            # budget tracker 已在每批实时累计，直接读它的费用
            result.cost = self.budget.cost
        else:
            # 没配 budget，费用为 0
            result.cost = 0.0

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

    def _finalize_audit(self, result: RunResult, record: dict | None) -> None:
        """写审计日志。"""
        if not self.audit or record is None:
            return
        try:
            self.audit.finalize_record(
                record,
                sessions_read=result.sessions_read,
                messages_read=result.messages_read,
                batches_processed=result.batches_processed,
                llm_calls=result.llm_calls,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                total_tokens=result.total_tokens,
                cost=result.cost,
                items_extracted=result.items_extracted,
                items_after_dedup=result.items_after_dedup,
                accepted=result.accepted,
                conflicts=result.conflicts,
                expired=result.expired,
                decayed=result.decayed,
                success=result.success,
                aborted_reason=result.aborted_reason,
                errors=result.errors,
            )
        except Exception as e:
            log.warning("audit finalize failed: %s", e)


class _AbortRun(Exception):
    """中断/熔断触发的终止，区别于 LLM 错误。

    不推进当前批次 cursor，pipeline 层捕获后记录 reason 并停止后续 session。
    """

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)
