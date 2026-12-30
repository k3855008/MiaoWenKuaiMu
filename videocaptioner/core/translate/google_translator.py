"""Google 翻译器"""

from typing import Callable, List, Optional

import requests

from videocaptioner.core.entities import SubtitleProcessData
from videocaptioner.core.translate.base import CONNECT_TIMEOUT, BaseTranslator, logger
from videocaptioner.core.translate.types import TargetLanguage, get_language_code
from videocaptioner.core.utils.cache import generate_cache_key


class GoogleTranslator(BaseTranslator):
    """谷歌翻译器

    使用官方免费 gtx 端点(translate.googleapis.com/translate_a/single)。
    旧版用的 translate.google.com/m 移动网页端点限流极严(实测 429)。
    注意: 谷歌服务在国内需开启代理才能访问, UI 与文档均已注明。
    """

    def __init__(
        self,
        thread_num: int,
        batch_num: int,
        target_language: TargetLanguage,
        timeout: int,
        update_callback: Optional[Callable],
    ):
        super().__init__(
            thread_num=thread_num,
            batch_num=batch_num,
            target_language=target_language,
            update_callback=update_callback,
        )
        self.timeout = timeout
        self.session = requests.Session()
        self.endpoint = "https://translate.googleapis.com/translate_a/single"
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        }

    def _translate_chunk(
        self, subtitle_chunk: List[SubtitleProcessData]
    ) -> List[SubtitleProcessData]:
        """翻译字幕块"""
        target_lang = get_language_code(self.target_language, "google")

        for data in subtitle_chunk:
            try:
                text = data.original_text[:5000]  # google translate max length
                response = self.session.get(
                    self.endpoint,
                    params={
                        "client": "gtx",
                        "sl": "auto",
                        "tl": target_lang,
                        "dt": "t",
                        "q": text,
                    },
                    headers=self.headers,
                    timeout=(CONNECT_TIMEOUT, self.timeout),
                )

                if response.status_code == 400:
                    logger.warning(f"Google Translate returned 400 error {data.index}")
                    continue

                response.raise_for_status()
                segments = response.json()[0] or []
                # gtx 句段已保留原文的空格/标点结构, 直接拼接即可
                translated = "".join(
                    seg[0] for seg in segments if seg and seg[0]
                )
                if translated:
                    data.translated_text = translated
                else:
                    logger.warning(f"Cannot extract translation from Google response: {data.index}")
            except Exception as e:
                logger.error(f"Google translation failed {data.index}: {str(e)}")

        return subtitle_chunk

    def _get_cache_key(self, chunk: List[SubtitleProcessData]) -> str:
        """生成缓存键"""
        class_name = self.__class__.__name__
        chunk_key = generate_cache_key(chunk)
        lang = self.target_language.value
        return f"{class_name}:{chunk_key}:{lang}"
