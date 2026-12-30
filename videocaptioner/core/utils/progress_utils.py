"""统一的进度单调钳制工具。

提供三种场景的进度钳制：
1. 单线程顺序阶段：ProgressClamper
2. 多线程并行 chunk 场景：ParallelProgressClamper
3. 简单函数式调用：monotonic_progress
"""

import threading
from dataclasses import dataclass, field
from typing import Optional


def monotonic_progress(last: int, current: int) -> int:
    """返回钳制后的进度（不小于 last）。"""
    return max(last, current)


class ProgressClamper:
    """有状态的进度钳制器，适用于单线程顺序阶段。

    用法：
        clamper = ProgressClamper()
        # 每次收到进度回调
        clamped = clamper.clamp(value)
        emit_progress(clamped, msg)
    """

    def __init__(self, initial: int = 0):
        self._last = initial

    def clamp(self, value: int) -> int:
        """钳制进度值，保证单调不减。"""
        if value < self._last:
            return self._last
        self._last = value
        return value

    @property
    def last(self) -> int:
        return self._last

    def reset(self, value: int = 0):
        self._last = value


class ParallelProgressClamper:
    """多线程并行场景的进度钳制（chunked_asr 专用）。

    每个 chunk 独立报告进度，聚合为整体进度并钳制。

    用法：
        clamper = ParallelProgressClamper(total_chunks)
        # 在每个 chunk 的回调中
        overall = clamper.update_chunk(idx, progress)
        if overall is not None:
            emit_progress(overall, msg)
    """

    def __init__(self, total_chunks: int):
        self._progress = [0] * total_chunks
        self._last_overall = 0
        self._lock = threading.Lock()

    def update_chunk(self, idx: int, progress: int) -> Optional[int]:
        """更新某 chunk 进度，返回整体进度（仅当整体进度增加时）。"""
        with self._lock:
            if idx >= len(self._progress):
                return None
            self._progress[idx] = progress
            overall = sum(self._progress) // len(self._progress)
            if overall > self._last_overall:
                self._last_overall = overall
                return overall
            return None

    @property
    def last_overall(self) -> int:
        return self._last_overall

    def reset(self):
        self._progress = [0] * len(self._progress)
        self._last_overall = 0


@dataclass
class BatchTaskProgress:
    """批量任务的进度状态，内嵌钳制器。"""
    file_path: str
    clamper: ProgressClamper = field(default_factory=ProgressClamper)
    cancelled: bool = False
