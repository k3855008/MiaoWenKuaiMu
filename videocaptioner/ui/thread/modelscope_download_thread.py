import io
import logging
import sys
import threading
import time
from typing import Callable

from modelscope.hub.callback import ProgressCallback
from modelscope.hub.snapshot_download import snapshot_download
from PyQt5.QtCore import QThread, pyqtSignal


def _format_size(bytes_size: float) -> str:
    """格式化文件大小（与 file_download_thread.RequestsDownloader 一致）"""
    size = float(bytes_size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}TB"


class SuppressOutput:
    """上下文管理器：抑制 stdout/stderr 和 modelscope 日志

    进程级 stdout 替换在并发下载时会互相覆盖恢复句柄，
    用计数锁保证：嵌套/并发进入时只在外层进入与最外层退出时切换。
    """

    _lock = threading.Lock()
    _depth = 0
    _saved = (None, None)

    def __enter__(self):
        with SuppressOutput._lock:
            if SuppressOutput._depth == 0:
                SuppressOutput._saved = (sys.stdout, sys.stderr)
                sys.stdout = io.StringIO()
                sys.stderr = io.StringIO()
            SuppressOutput._depth += 1
        self._loggers: dict[str, int] = {}
        for name in ["modelscope", "tqdm"]:
            logger = logging.getLogger(name)
            self._loggers[name] = logger.level
            logger.setLevel(logging.CRITICAL)
        return self

    def __exit__(self, *args):
        for name, level in self._loggers.items():
            logging.getLogger(name).setLevel(level)
        with SuppressOutput._lock:
            SuppressOutput._depth -= 1
            if SuppressOutput._depth == 0:
                sys.stdout, sys.stderr = SuppressOutput._saved


def create_progress_callback_class(
    progress_callback: Callable[[int, str], None],
) -> type[ProgressCallback]:
    """创建一个自定义的 ProgressCallback 类，用于接收下载进度"""

    class CustomProgressCallback(ProgressCallback):
        def __init__(self, filename: str, file_size: int):
            super().__init__(filename, file_size)
            self.downloaded = 0
            # 网速：0.5s 滑动窗口采样，数字稳定不乱跳
            self._last_time = time.perf_counter()
            self._last_bytes = 0
            self._speed_text = "计算中..."

        def update(self, size: int):
            self.downloaded += size
            now = time.perf_counter()
            if now - self._last_time >= 0.5:
                rate = (self.downloaded - self._last_bytes) / (now - self._last_time)
                self._speed_text = f"{_format_size(rate)}/s"
                self._last_time, self._last_bytes = now, self.downloaded
            if self.file_size > 0:
                percentage = min(int(self.downloaded * 100 / self.file_size), 99)
                progress_callback(
                    percentage,
                    f"{self.filename}: "
                    f"{_format_size(self.downloaded)} / {_format_size(self.file_size)}"
                    f" · {self._speed_text}",
                )

        def end(self):
            pass

    return CustomProgressCallback


class ModelscopeDownloadThread(QThread):
    progress = pyqtSignal(int, str)
    error = pyqtSignal(str)
    download_finished = pyqtSignal()  # 下载成功；改名避免遮蔽 QThread 内建 finished

    def __init__(self, model_id: str, save_path: str):
        super().__init__()
        self.model_id = model_id
        self.save_path = save_path

    def run(self):
        try:
            self.progress.emit(0, self.tr("开始下载..."))

            callback_class = create_progress_callback_class(self.progress.emit)

            with SuppressOutput():
                snapshot_download(
                    self.model_id,
                    local_dir=self.save_path,
                    progress_callbacks=[callback_class],
                )

            self.progress.emit(100, self.tr("下载完成"))
            self.download_finished.emit()

        except Exception as e:
            self.error.emit(str(e))


if __name__ == "__main__":
    import sys

    from PyQt5.QtCore import QCoreApplication

    app = QCoreApplication(sys.argv)
    model_id = "pengzhendong/faster-whisper-tiny"
    save_path = r"models/faster-whisper-tiny"
    downloader = ModelscopeDownloadThread(model_id, save_path)

    def on_progress(percentage, message):
        print(f"进度: {message}")

    def on_error(error_msg):
        print(f"错误: {error_msg}")
        app.quit()

    def on_finished():
        print("下载完成！")
        app.quit()

    downloader.progress.connect(on_progress)
    downloader.error.connect(on_error)
    downloader.download_finished.connect(on_finished)

    print(f"开始下载模型 {model_id}")
    downloader.start()

    sys.exit(app.exec_())
