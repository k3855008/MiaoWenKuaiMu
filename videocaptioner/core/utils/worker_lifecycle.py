"""Worker 生命周期管理工具

SubtitleSplitter / SubtitleOptimizer / BaseTranslator 等 worker 均持有
ThreadPoolExecutor(非守护线程)。正常跑完或异常退出时都必须调用 stop()
释放, 否则残留的空闲线程会阻塞解释器退出（表现为"关窗后进程残留"）。

本模块提供统一的上下文管理器, 避免各处重复书写 try/finally + stop()。
"""

from contextlib import contextmanager
from typing import Any, Iterator

from .logger import setup_logger

logger = setup_logger("worker_lifecycle")


@contextmanager
def managed_workers(*workers: Any) -> Iterator[tuple]:
    """统一管理一组 worker 的生命周期: 退出时逐个调用 stop()。

    用法:
        with managed_workers(splitter, optimizer, translator):
            ...  # 使用 worker

    退出时（含异常路径）按传入顺序为每个非 None 的 worker 调用 stop()；
    单个 worker 的 stop() 出错不阻断其余的清理，仅记录日志。

    Args:
        *workers: 持有 stop() 方法的 worker 对象（None 会被跳过）

    Yields:
        workers 元组
    """
    try:
        yield workers
    finally:
        for worker in workers:
            if worker is None:
                continue
            try:
                worker.stop()  # type: ignore[attr-defined]
            except Exception as e:
                logger.error("停止 worker(%s) 时出错: %s", type(worker).__name__, e)
