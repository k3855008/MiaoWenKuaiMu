import os
import shutil
import subprocess
import time
from abc import ABC, abstractmethod
from pathlib import Path

import requests
from PyQt5.QtCore import QThread, pyqtSignal

from videocaptioner.config import CACHE_PATH
from videocaptioner.core.utils.logger import setup_logger
from videocaptioner.core.utils.platform_utils import get_subprocess_kwargs

logger = setup_logger("download_thread")


class BaseDownloader(ABC):
    """下载器基类"""

    def __init__(self, url: str, save_path: Path, progress_callback):
        self.url = url
        self.save_path = save_path
        self.progress_callback = progress_callback
        self._cancelled = False

    @abstractmethod
    def download(self) -> bool:
        """执行下载，返回是否成功"""
        pass

    def cancel(self):
        """取消下载"""
        self._cancelled = True


class Aria2Downloader(BaseDownloader):
    """aria2c 多线程下载器"""

    def __init__(self, url: str, save_path: Path, progress_callback):
        super().__init__(url, save_path, progress_callback)
        self.process = None

    @staticmethod
    def is_available() -> bool:
        """检查 aria2c 是否可用"""
        return shutil.which("aria2c") is not None

    @staticmethod
    def _purge_stale_cache(temp_dir: Path, max_age_days: int = 7):
        """清理下载缓存目录里超过 max_age_days 的残留半成品/控制文件。

        保留近期文件是为了 aria2c --continue 断点续传；超过 7 天的
        （URL 已换、任务早已放弃）统一清掉，防止目录无限膨胀。
        """
        try:
            now = time.time()
            for f in temp_dir.iterdir():
                try:
                    if now - f.stat().st_mtime > max_age_days * 86400:
                        f.unlink(missing_ok=True)
                except OSError:
                    pass
        except OSError:
            pass

    @staticmethod
    def _cleanup_temp(temp_file: Path):
        """删除半成品与 aria2 控制文件"""
        for p in (temp_file, Path(str(temp_file) + ".aria2")):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass

    def download(self) -> bool:
        temp_dir = CACHE_PATH / "download_cache"
        temp_dir.mkdir(parents=True, exist_ok=True)
        self._purge_stale_cache(temp_dir)
        temp_file = temp_dir / self.save_path.name
        # stderr 落盘而非管道：aria2c stderr 大量输出时管道填满会双向死锁，
        # 文件方式既能保留错误信息又无死锁风险
        err_log = temp_dir / f"{temp_file.name}.err.log"

        cmd = [
            "aria2c",
            "--no-conf",
            "--show-console-readout=false",
            "--summary-interval=1",
            "--max-connection-per-server=2",
            "--split=2",
            "--connect-timeout=10",
            "--timeout=10",
            "--max-tries=2",
            "--retry-wait=1",
            "--continue=true",
            "--auto-file-renaming=false",
            "--allow-overwrite=true",
            "--check-certificate=false",
            f"--dir={temp_dir}",
            f"--out={temp_file.name}",
            self.url,
        ]

        # stderr 落盘而非管道：aria2c stderr 大量输出时管道填满会双向死锁，
        # 文件方式既能保留错误信息又无死锁风险。句柄要显式关闭，
        # 否则 Windows 上 finally 里的 unlink 会因文件被占用而失败。
        err_f = open(err_log, "w", encoding="utf-8", errors="replace")
        subprocess_args = {
            "stdout": subprocess.PIPE,
            "stderr": err_f,
            "universal_newlines": True,
            "encoding": "utf-8",
            **get_subprocess_kwargs(),
        }

        logger.info(f"使用 aria2c 下载: {self.url}")
        try:
            self.process = subprocess.Popen(cmd, **subprocess_args)
        except Exception:
            err_f.close()
            raise

        cancelled = False
        while True:
            if self._cancelled:
                cancelled = True
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
                break

            if self.process.poll() is not None:
                break

            line = self.process.stdout.readline()
            self._parse_progress(line)

        try:
            self.process.stdout.close()
        except OSError:
            pass

        try:
            if cancelled:
                # 用户主动取消：清掉半成品与控制文件
                self._cleanup_temp(temp_file)
                return False

            if self.process.returncode == 0:
                self.save_path.parent.mkdir(parents=True, exist_ok=True)
                os.replace(str(temp_file), self.save_path)  # 目标已存在时也能覆盖
                self._cleanup_temp(temp_file)  # 清掉可能残留的 .aria2 控制文件
                return True
            else:
                error = ""
                try:
                    error = err_log.read_text(encoding="utf-8", errors="replace")[-2000:]
                except OSError:
                    pass
                logger.error(f"aria2c 下载失败: {error or self.process.returncode}")
                # 失败保留半成品（供同 URL 断点续传），超 7 天会被 _purge_stale_cache 回收
                return False
        finally:
            # 先关句柄再删文件：Windows 上句柄未关时 unlink 必然 PermissionError
            try:
                err_f.close()
            except OSError:
                pass
            try:
                err_log.unlink(missing_ok=True)
            except OSError:
                pass

    def _parse_progress(self, line: str):
        """解析 aria2c 输出格式: [#40ca1b 2.4MiB/74MiB(3%) CN:2 DL:3.9MiB ETA:18s]"""
        if "[#" not in line or "]" not in line:
            return

        try:
            progress_part = line.split("(")[1].split(")")[0]
            percent = float(progress_part.strip("%"))

            speed = "0"
            eta = ""
            if "DL:" in line:
                speed = line.split("DL:")[1].split()[0]
            if "ETA:" in line:
                eta = line.split("ETA:")[1].split("]")[0]

            status = f"速度: {speed}/s, 剩余: {eta}"
            self.progress_callback(percent, status)
        except Exception:
            pass

    def cancel(self):
        super().cancel()
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)  # GUI 线程调用，勿无限阻塞
            except subprocess.TimeoutExpired:
                self.process.kill()


class RequestsDownloader(BaseDownloader):
    """Python requests 下载器（回退方案）"""

    CHUNK_SIZE = 8192

    def download(self) -> bool:
        logger.info(f"使用 requests 下载: {self.url}")
        self.progress_callback(0, "正在连接...")

        temp_file = self.save_path.with_suffix(".tmp")
        response = None
        try:
            response = requests.get(self.url, stream=True, timeout=30)
            response.raise_for_status()
            total_size = int(response.headers.get("content-length", 0))
            downloaded = 0
            # 网速：0.5s 滑动窗口采样，数字稳定不乱跳
            last_time = time.perf_counter()
            last_bytes = 0
            speed_text = "计算中..."

            self.save_path.parent.mkdir(parents=True, exist_ok=True)

            with open(temp_file, "wb") as f:
                for chunk in response.iter_content(chunk_size=self.CHUNK_SIZE):
                    if self._cancelled:
                        return False
                    f.write(chunk)
                    downloaded += len(chunk)

                    now = time.perf_counter()
                    if now - last_time >= 0.5:
                        rate = (downloaded - last_bytes) / (now - last_time)
                        speed_text = f"{self._format_size(rate)}/s"
                        last_time, last_bytes = now, downloaded

                    if total_size > 0:
                        percent = (downloaded / total_size) * 100
                        status = (
                            f"已下载: {self._format_size(downloaded)}"
                            f" / {self._format_size(total_size)} · {speed_text}"
                        )
                        self.progress_callback(percent, status)

            # 下载完成后重命名（目标已存在时也能覆盖）
            os.replace(str(temp_file), self.save_path)
            return True

        except requests.RequestException as e:
            logger.error(f"requests 下载失败: {e}")
            return False
        finally:
            # 取消或异常退出时清理半成品 .tmp，避免残留损坏文件
            if temp_file.exists() and temp_file != self.save_path:
                try:
                    temp_file.unlink()
                except OSError:
                    pass
            if response is not None:
                try:
                    response.close()  # 取消路径及时释放连接，避免连接池占满
                except Exception:
                    pass

    @staticmethod
    def _format_size(bytes_size: int) -> str:
        """格式化文件大小"""
        size = float(bytes_size)
        for unit in ["B", "KB", "MB", "GB"]:
            if size < 1024:
                return f"{size:.1f}{unit}"
            size /= 1024
        return f"{size:.1f}TB"


class FileDownloadThread(QThread):
    """文件下载线程"""

    progress = pyqtSignal(float, str)
    download_finished = pyqtSignal()  # 改名避免遮蔽 QThread 内建 finished
    error = pyqtSignal(str)

    def __init__(self, url: str, save_path: str):
        super().__init__()
        self.url = url
        self.save_path = Path(save_path)
        self.downloader: BaseDownloader | None = None

    def run(self):
        try:
            self.progress.emit(0, self.tr("正在连接..."))

            # 选择下载器：优先 aria2c，否则回退到 requests
            if Aria2Downloader.is_available():
                self.downloader = Aria2Downloader(
                    self.url, self.save_path, self._on_progress
                )
            else:
                logger.info("aria2c 不可用，使用 requests 下载")
                self.downloader = RequestsDownloader(
                    self.url, self.save_path, self._on_progress
                )

            success = self.downloader.download()

            if success:
                self.download_finished.emit()
            else:
                self.error.emit(self.tr("下载失败"))

        except Exception as e:
            logger.exception("下载异常")
            self.error.emit(str(e))

    def _on_progress(self, percent: float, status: str):
        """进度回调"""
        self.progress.emit(percent, status)

    def stop(self):
        """停止下载"""
        if self.downloader:
            self.downloader.cancel()
