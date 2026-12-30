import queue
import threading
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Dict, Optional

from PyQt5.QtCore import QThread, pyqtSignal

from videocaptioner.core.constants import (
    PROGRESS_WEIGHT_SUBTITLE_THIRD,
    PROGRESS_WEIGHT_SYNTHESIS_THIRD,
    PROGRESS_WEIGHT_TRANSCRIBE_HALF,
    PROGRESS_WEIGHT_TRANSCRIBE_THIRD,
)
from videocaptioner.core.entities import (
    BatchTaskStatus,
    BatchTaskType,
    TranscribeTask,
)
from videocaptioner.core.utils.logger import setup_logger
from videocaptioner.core.utils.progress_utils import ProgressClamper
from videocaptioner.ui.task_factory import TaskFactory
from videocaptioner.ui.thread.subtitle_thread import SubtitleThread
from videocaptioner.ui.thread.transcript_thread import TranscriptThread
from videocaptioner.ui.thread.video_synthesis_thread import VideoSynthesisThread

logger = setup_logger("batch_process_thread")


@dataclass
class BatchTask:
    file_path: str
    task_type: BatchTaskType
    status: BatchTaskStatus = BatchTaskStatus.WAITING
    progress: int = 0
    error_message: str = ""
    current_thread: Optional[QThread] = None
    cancelled: bool = False
    clamper: ProgressClamper = field(default_factory=ProgressClamper)


class BatchProcessThread(QThread):
    # 信号定义
    task_progress = pyqtSignal(str, int, str)  # file_path, progress, status
    task_error = pyqtSignal(str, str)  # file_path, error_message
    task_completed = pyqtSignal(str)  # file_path
    state_changed = pyqtSignal(bool)  # True=已暂停, False=运行中

    def __init__(self):
        super().__init__()
        self.task_queue = queue.Queue()
        self.current_tasks: Dict[str, BatchTask] = {}
        self.max_concurrent_tasks = self._load_max_concurrent()
        self.is_running = False
        self.is_paused = False
        self.factory = TaskFactory()
        self.threads = []  # 保存所有创建的线程
        # stop_all 后转入保活列表的线程：防止运行中的 QThread 被 GC 回收
        # 其 C++ 对象导致崩溃；下次 stop_all 时旧的 retired 一并合并，
        # 线程自然退出后引用随 BatchProcessThread 一起释放。
        self._retired_threads: list = []

        # 调度唤醒事件：取代原先 0.1s 的忙等轮询。
        # 每当"有新任务入队 / 有任务结束 / 并发数或暂停状态变化"时 set()，
        # 调度循环随即被唤醒立即决策；无事件时最多阻塞等待 0.5s 兜底。
        self._wake = threading.Event()

    @staticmethod
    def _load_max_concurrent() -> int:
        """从配置读取并发数，失败时回退为 1。"""
        try:
            from videocaptioner.ui.common.config import cfg

            return int(cfg.batch_max_concurrent.value)
        except Exception:
            return 1

    def set_max_concurrent(self, value: int):
        """调整并发上限并立即唤醒调度循环生效。"""
        self.max_concurrent_tasks = max(1, int(value))
        self._wake.set()

    def pause(self):
        """暂停调度：不再派发新任务，当前正在跑的任务会正常跑完。

        子线程（转录 / 合成）多为不可中断的外部进程，强行暂停会留下半成品，
        因此暂停语义定在"调度层"——这既能立刻止住后续任务，也不会污染产物。
        """
        if not self.is_paused:
            self.is_paused = True
            self.state_changed.emit(True)

    def resume(self):
        """恢复调度。"""
        if self.is_paused:
            self.is_paused = False
            self.state_changed.emit(False)
            self._wake.set()

    def add_task(self, task: BatchTask) -> bool:
        """入队一个任务。返回 False 表示重复任务被拒绝。

        同一文件重复入队会让 current_tasks 的键被第二个 BatchTask 覆盖，
        第一个任务完成时的释放/回调就会作用在错误的对象上。
        """
        if task.file_path in self.current_tasks or any(
            t.file_path == task.file_path for t in list(self.task_queue.queue)
        ):
            logger.warning("任务已在队列中或正在运行, 跳过重复添加: %s", task.file_path)
            return False
        self.task_queue.put(task)
        self.current_tasks[task.file_path] = task
        self._wake.set()
        if not self.isRunning():
            self.is_running = True
            self.start()
        return True

    def run(self):
        while self.is_running:
            running_tasks = sum(
                1
                for task in self.current_tasks.values()
                if task.status == BatchTaskStatus.RUNNING
            )

            if self.is_paused or running_tasks >= self.max_concurrent_tasks:
                # 无空位或已暂停：等待事件唤醒（含 0.5s 兜底超时，防止事件丢失）
                self._wake.wait(0.5)
                self._wake.clear()
                continue

            try:
                task = self.task_queue.get_nowait()
            except queue.Empty:
                self._wake.wait(0.5)
                self._wake.clear()
                continue

            self._process_task(task)

    def _process_task(self, batch_task: BatchTask):
        try:
            # 取消竞争守卫：任务可能在排队期间被取消（stop_all / stop_task），
            # 已取消的任务不再启动任何子线程
            if batch_task.cancelled:
                batch_task.status = BatchTaskStatus.FAILED
                self._release_task(batch_task)
                return

            batch_task.status = BatchTaskStatus.RUNNING
            self.task_progress.emit(
                batch_task.file_path, 0, str(BatchTaskStatus.RUNNING)
            )

            if batch_task.task_type == BatchTaskType.TRANSCRIBE:
                self._handle_transcribe_task(batch_task)
            elif batch_task.task_type == BatchTaskType.SUBTITLE:
                self._handle_subtitle_task(batch_task)
            elif batch_task.task_type == BatchTaskType.TRANS_SUB:
                self._handle_trans_sub_task(batch_task)
            elif batch_task.task_type == BatchTaskType.FULL_PROCESS:
                self._handle_full_process_task(batch_task)

        except Exception as e:
            logger.exception(f"处理任务失败: {str(e)}")
            batch_task.status = BatchTaskStatus.FAILED
            batch_task.error_message = str(e)
            # 兜底释放：派发阶段抛异常时若不释放，任务会永久留在
            # current_tasks 里，同文件本会话内再也无法入队
            self._release_task(batch_task)
            self.task_error.emit(batch_task.file_path, str(e))

    def _emit_progress(self, batch_task: BatchTask, progress: int, message: str):
        """进度钳制为单调递增后转发（防阶段切换导致的进度倒退）。"""
        progress = batch_task.clamper.clamp(progress)
        self.task_progress.emit(batch_task.file_path, progress, message)

    def _on_progress_wrapper(self, batch_task: BatchTask, progress: int, message: str):
        """进度信号包装器"""
        self._emit_progress(batch_task, progress, message)

    def _fail_task(self, batch_task: BatchTask, error: str):
        """统一的任务失败处理。

        多阶段任务(转录→字幕→合成)的中间阶段是在信号回调里启动的，
        若其中抛出异常而未被捕获，异常会逃逸到 Qt 事件循环 —— 此时
        batch_task.status 仍停留在 RUNNING，由于并发上限为 1，
        队列会被永久卡死、后续任务一个都不会执行。所有阶段回调都必须
        经由这里收口失败状态。
        """
        logger.error("任务失败 [%s]: %s", batch_task.file_path, error)
        if batch_task.cancelled:
            # 用户主动取消后的收尾报错不必弹出，否则会看到"取消成功了却报错"
            batch_task.status = BatchTaskStatus.FAILED
            batch_task.error_message = error
            self._release_task(batch_task)
            return
        batch_task.status = BatchTaskStatus.FAILED
        batch_task.error_message = error
        self._release_task(batch_task)
        self.task_error.emit(batch_task.file_path, error)

    def _release_task(self, batch_task: BatchTask):
        """任务结束后释放线程/任务引用，避免长期驻留内存。"""
        if batch_task.current_thread in self.threads:
            self.threads.remove(batch_task.current_thread)
        batch_task.current_thread = None
        self.current_tasks.pop(batch_task.file_path, None)
        # 任务让出并发位，唤醒调度立即取下一个
        self._wake.set()

    def _on_error_wrapper(self, batch_task: BatchTask, error: str):
        """错误信号包装器"""
        self._fail_task(batch_task, error)

    def _on_finished_wrapper(self, batch_task: BatchTask, *args):
        """完成信号包装器

        注意必须用 *args：不同线程类的 finished 信号参数个数不同
        （TranscriptThread 传任务对象、SubtitleThread 传 (video, subtitle)
        两个字符串），签名写死会在信号发射时抛 TypeError。
        """
        if batch_task.cancelled:
            # 已取消：不报完成、不提示成功，仅释放占用
            self._release_task(batch_task)
            return
        batch_task.status = BatchTaskStatus.COMPLETED
        batch_task.progress = 100
        self._release_task(batch_task)
        self.task_completed.emit(batch_task.file_path)

    def _handle_transcribe_task(self, batch_task: BatchTask):
        # self.max_concurrent_tasks = 3
        task = self.factory.create_transcribe_task(batch_task.file_path)
        thread = TranscriptThread(task)
        batch_task.current_thread = thread

        # 保存线程引用
        self.threads.append(thread)

        thread.progress.connect(  # type: ignore
            partial(self._on_progress_wrapper, batch_task)  # type: ignore
        )
        thread.error.connect(  # type: ignore
            partial(self._on_error_wrapper, batch_task)  # type: ignore
        )
        thread.finished.connect(  # type: ignore
            partial(self._on_finished_wrapper, batch_task)  # type: ignore
        )

        thread.start()

    def _handle_subtitle_task(self, batch_task: BatchTask):
        logger.info(f"开始处理字幕任务: {batch_task.file_path}")

        task = self.factory.create_subtitle_task(batch_task.file_path)
        thread = SubtitleThread(task)
        batch_task.current_thread = thread

        # 保存线程引用
        self.threads.append(thread)

        thread.progress.connect(  # type: ignore
            partial(self._on_progress_wrapper, batch_task)  # type: ignore
        )
        thread.error.connect(  # type: ignore
            partial(self._on_error_wrapper, batch_task)  # type: ignore
        )
        thread.finished.connect(  # type: ignore
            partial(self._on_finished_wrapper, batch_task)  # type: ignore
        )

        thread.start()

    def _handle_trans_sub_task(self, batch_task: BatchTask):
        trans_task = self.factory.create_transcribe_task(
            batch_task.file_path, need_next_task=True
        )
        thread = TranscriptThread(trans_task)
        batch_task.current_thread = thread
        self.current_tasks[batch_task.file_path] = batch_task

        # 保存线程引用
        self.threads.append(thread)

        thread.progress.connect(
            partial(self._on_trans_sub_progress_wrapper, batch_task)
        )
        thread.error.connect(partial(self._on_error_wrapper, batch_task))
        thread.finished.connect(
            partial(self._on_trans_sub_finished_wrapper, batch_task)
        )

        thread.start()

    def _on_trans_sub_progress_wrapper(
        self, batch_task: BatchTask, progress: int, message: str
    ):
        """转录+字幕任务进度包装器"""
        progress = int(progress * PROGRESS_WEIGHT_TRANSCRIBE_HALF)  # 转录占50%进度
        self._emit_progress(batch_task, progress, message)

    def _on_trans_sub_finished_wrapper(
        self, batch_task: BatchTask, task: TranscribeTask
    ):
        """转录+字幕任务：转录完成后接着跑字幕处理。"""
        try:
            if batch_task.current_thread in self.threads:
                self.threads.remove(batch_task.current_thread)

            if batch_task.cancelled:
                self._release_task(batch_task)
                return

            if not task.output_path or not Path(task.output_path).is_file():
                self._fail_task(batch_task, "转录未产出字幕文件")
                return

            subtitle_task = self.factory.create_subtitle_task(
                task.output_path, batch_task.file_path, need_next_task=True
            )
            thread = SubtitleThread(subtitle_task)
            batch_task.current_thread = thread
            self.threads.append(thread)

            thread.progress.connect(
                partial(self._on_trans_sub_subtitle_progress_wrapper, batch_task)
            )
            thread.error.connect(partial(self._on_error_wrapper, batch_task))
            thread.finished.connect(partial(self._on_finished_wrapper, batch_task))

            thread.start()
        except Exception as e:
            # 异常绝不能逃逸到 Qt 事件循环：那样任务会永远停在 RUNNING，
            # 并发上限为 1 时整条队列随之卡死。
            self._fail_task(batch_task, str(e))

    def _on_trans_sub_subtitle_progress_wrapper(
        self, batch_task: BatchTask, progress: int, message: str
    ):
        """转录+字幕任务字幕进度包装器"""
        progress = int(100 * PROGRESS_WEIGHT_TRANSCRIBE_HALF + progress * PROGRESS_WEIGHT_TRANSCRIBE_HALF)  # 字幕处理占后50%进度
        self._emit_progress(batch_task, progress, message)

    def _handle_full_process_task(self, batch_task: BatchTask):
        # 首先创建转录任务
        trans_task = self.factory.create_transcribe_task(
            batch_task.file_path, need_next_task=True
        )
        thread = TranscriptThread(trans_task)
        batch_task.current_thread = thread

        # 保存线程引用
        self.threads.append(thread)

        thread.progress.connect(partial(self.on_full_process_progress, batch_task))
        thread.error.connect(partial(self._on_error_wrapper, batch_task))
        thread.finished.connect(partial(self.on_full_process_finished, batch_task))

        thread.start()

    def on_full_process_progress(
        self, batch_task: BatchTask, progress: int, message: str
    ):
        """处理全流程任务的转录进度"""
        if batch_task.status == BatchTaskStatus.RUNNING:
            progress_value = int(progress * PROGRESS_WEIGHT_TRANSCRIBE_THIRD)  # 转录占33%进度
            self._emit_progress(batch_task, progress_value, message)

    def on_full_process_finished(self, batch_task: BatchTask, task: TranscribeTask):
        """全流程：转录完成后开始字幕任务"""
        try:
            if batch_task.current_thread in self.threads:
                self.threads.remove(batch_task.current_thread)

            if batch_task.cancelled:
                self._release_task(batch_task)
                return

            if not task.output_path or not Path(task.output_path).is_file():
                self._fail_task(batch_task, "转录未产出字幕文件")
                return

            subtitle_task = self.factory.create_subtitle_task(
                task.output_path,
                batch_task.file_path,
                need_next_task=True,
            )
            thread = SubtitleThread(subtitle_task)
            batch_task.current_thread = thread
            self.threads.append(thread)

            thread.progress.connect(
                partial(self.on_full_process_subtitle_progress, batch_task)
            )
            thread.error.connect(partial(self._on_error_wrapper, batch_task))
            thread.finished.connect(
                partial(self.on_full_process_subtitle_finished, batch_task)
            )

            thread.start()
        except Exception as e:
            self._fail_task(batch_task, str(e))

    def on_full_process_subtitle_progress(
        self, batch_task: BatchTask, progress: int, message: str
    ):
        """处理全流程任务中字幕部分的进度"""
        if batch_task.status == BatchTaskStatus.RUNNING:
            progress_value = int(
                100 * PROGRESS_WEIGHT_TRANSCRIBE_THIRD + progress * PROGRESS_WEIGHT_SUBTITLE_THIRD
            )  # 字幕处理占中间33%进度
            self._emit_progress(batch_task, progress_value, message)

    def on_full_process_subtitle_finished(
        self, batch_task: BatchTask, video_path: str, subtitle_path: str
    ):
        """全流程：字幕完成后开始视频合成任务"""
        try:
            if batch_task.current_thread in self.threads:
                self.threads.remove(batch_task.current_thread)

            if batch_task.cancelled:
                self._release_task(batch_task)
                return

            # 阶段衔接文件校验：字幕/视频文件缺失时明确报错，
            # 而不是让合成线程在 ffmpeg 阶段报出难以定位的错误
            if not video_path or not Path(video_path).is_file():
                self._fail_task(batch_task, f"视频文件不存在, 无法合成: {video_path}")
                return
            if not subtitle_path or not Path(subtitle_path).is_file():
                self._fail_task(batch_task, f"字幕文件不存在, 无法合成: {subtitle_path}")
                return

            synthesis_task = self.factory.create_synthesis_task(
                video_path, subtitle_path
            )
            thread = VideoSynthesisThread(synthesis_task)
            batch_task.current_thread = thread
            self.threads.append(thread)

            thread.progress.connect(
                partial(self.on_full_process_synthesis_progress, batch_task)
            )
            thread.error.connect(partial(self._on_error_wrapper, batch_task))
            thread.finished.connect(partial(self._on_finished_wrapper, batch_task))

            thread.start()
        except Exception as e:
            self._fail_task(batch_task, str(e))

    def on_full_process_synthesis_progress(
        self, batch_task: BatchTask, progress: int, message: str
    ):
        """处理全流程任务中视频合成部分的进度"""
        if batch_task.status == BatchTaskStatus.RUNNING:
            progress_value = int(
                100 * (PROGRESS_WEIGHT_TRANSCRIBE_THIRD + PROGRESS_WEIGHT_SUBTITLE_THIRD)
                + progress * PROGRESS_WEIGHT_SYNTHESIS_THIRD
            )  # 视频合成占最后34%进度
            self._emit_progress(batch_task, progress_value, message)

    def stop_task(self, file_path: str):
        """取消单个任务：只停掉它，并把它从排队队列中摘掉。

        旧实现会**清空整个队列** —— 取消一个任务会连带丢弃所有仍在排队
        的任务（界面里行还留着，却永远不会被执行）。
        """
        task = self.current_tasks.pop(file_path, None)
        if task is not None:
            # 打上取消标记：子线程（转录/合成）多数没有 stop()，无法真正
            # 中断，但必须阻断后续阶段的启动，否则"取消"形同虚设。
            task.cancelled = True
            if task.current_thread is not None and hasattr(task.current_thread, "stop"):
                task.current_thread.stop()  # type: ignore

        # 仅剔除该文件对应的排队项，保留其余任务
        with self.task_queue.mutex:
            remaining = [t for t in self.task_queue.queue if t.file_path != file_path]
            self.task_queue.queue.clear()
            self.task_queue.queue.extend(remaining)
            self.task_queue.not_full.notify_all()

    def stop_all(self):
        self.is_running = False
        self.is_paused = False
        # 标记全部任务为已取消，阻断多阶段任务的后续阶段
        for task in self.current_tasks.values():
            task.cancelled = True
        # 唤醒调度循环，使其立即看到 is_running=False 并退出
        self._wake.set()
        # 停止所有线程。各线程类的 stop() 内部已自带 terminate + wait(3000)，
        # 这里不再二次 wait —— 旧实现双重等待会让关闭界面时 UI 冻结
        # 最长达 N×6 秒。
        for thread in list(self.threads):
            if hasattr(thread, "stop"):
                try:
                    thread.stop()  # type: ignore
                except Exception as e:
                    logger.error("停止线程失败: %s", e)
        # 不直接丢弃引用：仍在收尾的 QThread 被 Python GC 回收 C++ 对象会
        # 直接崩溃。转入 retired 列表保活，待其自然退出后由 UI 侧清理。
        self._retired_threads.extend(self.threads)
        self.threads = []
        self.current_tasks.clear()
        # 清空任务队列
        with self.task_queue.mutex:
            self.task_queue.queue.clear()
