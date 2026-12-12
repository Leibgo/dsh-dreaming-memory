"""空闲调度：idle 时触发一轮增量整理，用户回来立即暂停。

M5 实现：检测系统 idle 时间 + 内存/电量条件，满足则跑一轮，超时或用户回来则停。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass
class SchedulerConfig:
    idle_minutes: int = 10
    min_free_memory_gb: float = 4.0
    battery_ok: bool = True
    max_runtime_minutes: int = 30
    incremental_only: bool = True
    poll_interval_seconds: int = 30


class IdleScheduler:
    """空闲调度器。MVP 提供 run_once 和 run_loop 两个入口。"""

    def __init__(self, config: SchedulerConfig):
        self.config = config
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run_once(self, run_pipeline) -> None:
        """手动触发一轮。"""
        log.info("scheduler: run_once")
        run_pipeline()

    def run_loop(self, run_pipeline, idle_check, resource_check) -> None:
        """循环：满足 idle + 资源条件则跑一轮，超时或 stop() 退出。

        idle_check() -> float  返回系统空闲分钟数
        resource_check() -> bool  返回内存/电量是否满足
        """
        deadline = None
        while not self._stop:
            idle_min = idle_check()
            if idle_min >= self.config.idle_minutes and resource_check():
                if deadline is None:
                    deadline = time.monotonic() + self.config.max_runtime_minutes * 60
                    log.info("scheduler: start run (idle=%.1f min)", idle_min)
                try:
                    run_pipeline()
                except Exception as e:
                    log.exception("scheduler: pipeline error: %s", e)
                # 用户回来（idle 归零）→ 暂停本轮，允许当前 batch 跑完
                if idle_check() < 1.0:
                    log.info("scheduler: user back, pause")
                    deadline = None
                    time.sleep(self.config.poll_interval_seconds)
                    continue
                if time.monotonic() > deadline:
                    log.info("scheduler: max_runtime reached")
                    deadline = None
            else:
                deadline = None
            time.sleep(self.config.poll_interval_seconds)
