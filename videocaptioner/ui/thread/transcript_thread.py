import datetime
import tempfile
import threading
from pathlib import Path
from typing import Optional

from PyQt5.QtCore import QThread, pyqtSignal

from videocaptioner.core.asr import transcribe
from videocaptioner.core.entities import TranscribeOutputFormatEnum, TranscribeTask
from videocaptioner.core.utils.logger import setup_logger
from videocaptioner.core.utils.video_utils import video2audio

logger = setup_logger("transcript_thread")


class TranscriptThread(QThread):
    finished = pyqtSignal(TranscribeTask)
    progress = pyqtSignal(int, str)
    error = pyqtSignal(str)

    def __init__(self, task: TranscribeTask, cancel_event: Optional[threading.Event] = None):
        super().__init__()
        self.task = task
        self.cancel_event = cancel_event or threading.Event()

    def run(self):
        try:
            self.task.started_at = datetime.datetime.now()
            logger.info(f"\n{self.task.transcribe_config.print_config()}")

            self._validate_task()

            # 检查是否已下载字幕文件
            if self._check_downloaded_subtitle():
                return

            self._perform_transcription()

        except InterruptedError:
            logger.info("转录已被用户取消")
            self.progress.emit(100, self.tr("已终止"))
        except Exception as e:
            logger.exception("转录过程中发生错误: %s", str(e))
            # 只发 error: 界面在 error 处理里已把按钮复位为"重新转录",
            # 若再发 progress(100), 排队执行时会把按钮文本改回"转录失败"
            self.error.emit(str(e))

    def stop(self):
        """停止转录：协作式取消（终止 ffmpeg 子进程）后强制终止线程"""
        try:
            self.cancel_event.set()
            # 先给 run() 一个机会在取消点退出并清理 ffmpeg 子进程
            if not self.wait(800):
                self.terminate()
                if not self.wait(3000):
                    logger.warning("转录线程未能在超时内停止")
            self.progress.emit(100, self.tr("已终止"))
        except Exception as e:
            logger.error(f"停止转录线程时出错：{str(e)}")

    def _validate_task(self):
        """验证任务配置"""
        if not self.task.file_path:
            raise ValueError(self.tr("文件路径为空"))

        video_path = Path(self.task.file_path)
        if not video_path.exists():
            logger.error(f"视频文件不存在：{video_path}")
            raise ValueError(self.tr("视频文件不存在"))

        if not self.task.transcribe_config:
            raise ValueError(self.tr("转录配置为空"))

        if not self.task.output_path:
            raise ValueError(self.tr("输出路径为空"))

    def _check_downloaded_subtitle(self) -> bool:
        """检查是否存在下载的字幕文件"""
        if not (self.task.need_next_task and self.task.file_path):
            return False

        subtitle_dir = Path(self.task.file_path).parent / "subtitle"
        if not subtitle_dir.exists():
            return False

        downloaded_subtitles = list(subtitle_dir.glob("【下载字幕】*"))
        if not downloaded_subtitles:
            return False

        subtitle_file = downloaded_subtitles[0]
        self.task.output_path = str(subtitle_file)
        logger.info(f"字幕文件已下载，跳过转录。找到下载的字幕文件：{subtitle_file}")
        self.progress.emit(100, self.tr("字幕已下载"))
        self.finished.emit(self.task)
        return True

    def _perform_transcription(self):
        """执行转录流程"""
        assert self.task.file_path is not None
        assert self.task.transcribe_config is not None
        assert self.task.output_path is not None

        video_path = Path(self.task.file_path)

        self.progress.emit(5, self.tr("转换音频中"))
        logger.info("开始转换音频")

        # 创建临时音频文件（delete=False 避免 Windows 权限问题）
        temp_audio_file = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        temp_audio_path = temp_audio_file.name
        temp_audio_file.close()  # 立即关闭文件句柄，让 ffmpeg 可以写入

        try:
            # 转换音频文件
            # 获取选中的音轨索引（如果有）
            audio_track_index = self.task.selected_audio_track_index
            is_success = video2audio(
                str(video_path),
                output=temp_audio_path,
                audio_track_index=audio_track_index,
                cancel_event=self.cancel_event,
            )
            if self.cancel_event.is_set():
                raise InterruptedError
            if not is_success:
                logger.error("音频转换失败")
                raise RuntimeError(self.tr("音频转换失败"))

            self.progress.emit(20, self.tr("语音转录中"))
            logger.info("开始语音转录")

            # 进行转录
            asr_data = transcribe(
                temp_audio_path,
                self.task.transcribe_config,
                callback=self.progress_callback,
            )
            if self.cancel_event.is_set():
                raise InterruptedError

            # 空结果必须显式报错。否则会继续写出空的字幕文件，一路"成功"
            # 到合成阶段，最终产出一个没有字幕的视频并提示"完成"，
            # 用户完全不知道发生了什么。
            if not asr_data or not asr_data.segments:
                raise RuntimeError(
                    self.tr(
                        "未识别到任何语音内容。请确认视频包含人声；"
                        "若已开启人声分离/VAD，可尝试关闭后重试。"
                    )
                )

            # 保存字幕文件（根据配置的输出格式）
            output_path = Path(self.task.output_path)
            output_format_enum = self.task.transcribe_config.output_format
            base_path = output_path.with_suffix("")

            # 根据选择的格式导出
            if output_format_enum == TranscribeOutputFormatEnum.ALL:
                formats_to_export = [
                    fmt.value.lower()
                    for fmt in TranscribeOutputFormatEnum
                    if fmt != TranscribeOutputFormatEnum.ALL
                ]
            else:
                formats_to_export = [output_format_enum.value.lower()]

            if self.task.need_next_task:
                formats_to_export.append(TranscribeOutputFormatEnum.SRT.value.lower())
            formats_to_export = list(set(formats_to_export))

            # 保存字幕文件
            for fmt in formats_to_export:
                save_path = f"{base_path}.{fmt}"
                asr_data.save(save_path)
                logger.info("%s 字幕文件已保存到: %s", fmt.upper(), save_path)

            self.progress.emit(100, self.tr("转录完成"))
            self.finished.emit(self.task)
        finally:
            Path(temp_audio_path).unlink(missing_ok=True)

    def progress_callback(self, value, message):
        # 取消点：分块转录时此回调在 worker 线程执行，抛异常经
        # future.result() 传播回 run()，从而实现转录阶段的协作式取消。
        if self.cancel_event.is_set():
            raise InterruptedError
        progress = min(20 + (value * 0.8), 100)
        self.progress.emit(int(progress), message)
