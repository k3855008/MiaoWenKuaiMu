from PyQt5.QtCore import QThread, pyqtSignal

from videocaptioner.config import CACHE_PATH
from videocaptioner.core.entities import VideoInfo
from videocaptioner.core.utils.logger import setup_logger
from videocaptioner.core.utils.video_utils import get_video_info

logger = setup_logger("video_info_thread")


class VideoInfoThread(QThread):
    info_finished = pyqtSignal(VideoInfo)  # 改名避免遮蔽 QThread 内建 finished
    error = pyqtSignal(str)

    def __init__(self, file_path):
        super().__init__()
        self.file_path = file_path

    def run(self):
        try:
            # 缩略图固定输出到缓存目录并复用同一路径。
            # 旧实现按 "<文件名>_thumbnail.jpg" 写到系统临时目录且从不清理，
            # 处理过的每个视频都会在 %TEMP% 里留下一个永久 jpg。
            # 该缩略图只服务于"当前载入的那个视频"，用固定路径即可。
            CACHE_PATH.mkdir(parents=True, exist_ok=True)
            thumbnail_path = str(CACHE_PATH / "video_thumbnail.jpg")

            # 使用统一的 get_video_info 函数
            video_info = get_video_info(self.file_path, thumbnail_path=thumbnail_path)

            if video_info:
                self.info_finished.emit(video_info)
            else:
                self.error.emit("无法获取媒体文件信息，请确保文件格式正确")

        except Exception as e:
            logger.exception("获取视频信息时出错")
            self.error.emit(str(e))
