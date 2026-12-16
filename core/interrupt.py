"""中断信号机制。

用文件信号：Node 端 kill 进程前先写一个信号文件，
pipeline 在批次边界检查文件是否存在。即使 kill 没杀掉（SIGTERM 被忽略），
文件信号也能让 pipeline 在下一批边界主动停。

信号文件路径默认 <store_path>/.interrupt，可配置。

也支持基于 PID 的中断检查：Node 端写当前 run 的 PID 到信号文件，
pipeline 检查自身 PID 是否匹配，不匹配说明已被替换，也停。
"""

from __future__ import annotations

import os
from pathlib import Path


class InterruptSignal:
    """文件式中断信号。

    pipeline 在每个批次边界调 check()，返回 True 则停止后续批次；
    当前已完成批次已经推进 cursor。
    Node 端调 trigger() 写信号文件，pipeline 跑完或终止后调 clear() 清理。
    """

    def __init__(self, signal_path: str | Path):
        self.path = Path(signal_path)

    def trigger(self, pid: int | None = None) -> None:
        """写中断信号文件。可选写 PID。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        content = str(pid) if pid is not None else "stop"
        try:
            self.path.write_text(content, encoding="utf-8")
        except OSError:
            pass

    def check(self) -> bool:
        """检查信号文件是否存在。存在即中断。"""
        try:
            return self.path.exists()
        except OSError:
            return False

    def clear(self) -> None:
        """清理信号文件。run 开始和结束时都调。"""
        try:
            if self.path.exists():
                self.path.unlink()
        except OSError:
            pass

    def reason(self) -> str:
        """读信号文件内容作为中断原因（用于审计日志）。"""
        try:
            return self.path.read_text(encoding="utf-8").strip()
        except OSError:
            return "interrupted"
