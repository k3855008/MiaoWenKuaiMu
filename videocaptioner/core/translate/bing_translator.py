"""Bing 翻译器"""

from typing import Callable, List, Optional

import requests

from videocaptioner.core.entities import SubtitleProcessData
from videocaptioner.core.translate.base import CONNECT_TIMEOUT, BaseTranslator, logger
from videocaptioner.core.translate.types import TargetLanguage, get_language_code
from videocaptioner.core.utils.cache import generate_cache_key


class BingTranslator(BaseTranslator):
    """必应翻译器

    2026-10 起微软关闭了免费匿名通道(edge auth 404), 引擎本身仍在:
    填入 Azure「翻译器」资源密钥(免费层每月 200 万字符)即可继续使用
    官方 API。无密钥时走旧匿名流程(当前必然失败), 仅兼容自定义网关。
    """

    def __init__(
        self,
        thread_num: int,
        batch_num: int,
        target_language: TargetLanguage,
        update_callback: Optional[Callable],
        api_key: str = "",
        api_base: str = "",
        region: str = "",
    ):
        super().__init__(
            thread_num=thread_num,
            batch_num=batch_num,
            target_language=target_language,
            update_callback=update_callback,
        )
        self.timeout = 20
        self.session = requests.Session()
        self.api_key = (api_key or "").strip()
        self.region = (region or "").strip()
        base = (api_base or "").strip().rstrip("/")
        self.custom_base = bool(base)
        self.legacy_anonymous = not self.api_key and not self.custom_base
        # Azure 官方全球端点; Edge 专用端点仅旧匿名流程使用
        self.official_base = (
            base or "https://api.cognitive.microsofttranslator.com"
        )
        # 自定义网关地址若已带 /translate 路径则不重复拼接
        self.translate_endpoint = (
            self.official_base + "/translate"
            if not self.official_base.endswith("/translate")
            else self.official_base
        )

        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
        }

        if self.api_key:
            # Azure 官方凭证流程
            self.headers["Ocp-Apim-Subscription-Key"] = self.api_key
            if self.region:
                self.headers["Ocp-Apim-Subscription-Region"] = self.region
        elif self.legacy_anonymous:
            # 旧免费匿名流程(微软已关闭, init 会失败并给出明确报错)
            self.auth_endpoint = "https://edge.microsoft.com/translate/auth"
            self._init_session()
        # 自定义网关且无密钥: 不加凭证直接调用, 由网关决定鉴权

    def _init_session(self):
        """初始化会话，获取必要的token"""
        try:
            response = self.session.get(self.auth_endpoint, timeout=self.timeout)
            response.raise_for_status()
            self.auth_token = response.text
            self.headers["authorization"] = f"Bearer {self.auth_token}"
        except Exception as e:
            logger.error(f"Failed to init Bing session: {str(e)}")
            raise RuntimeError(f"Failed to init Bing session: {str(e)}")

    def _translate_chunk(
        self, subtitle_chunk: List[SubtitleProcessData]
    ) -> List[SubtitleProcessData]:
        """翻译字幕块"""
        target_lang = get_language_code(self.target_language, "bing")

        # 准备批量翻译的数据
        texts_to_translate = [
            {"Text": data.original_text[:5000]} for data in subtitle_chunk
        ]

        if texts_to_translate:
            try:
                params = {
                    "to": target_lang,
                    "api-version": "3.0",
                    "includeSentenceLength": "true",
                }

                response = self.session.post(
                    self.translate_endpoint,
                    params=params,
                    headers=self.headers,
                    json=texts_to_translate,
                    timeout=(CONNECT_TIMEOUT, self.timeout),
                )
                response.raise_for_status()
                translations = response.json()

                # 处理翻译结果
                for i, translation in enumerate(translations):
                    subtitle_chunk[i].translated_text = translation["translations"][0][
                        "text"
                    ]

            except Exception as e:
                logger.error(f"Bing translation failed: {str(e)}")
                resp = locals().get("response")
                # 401/403 时仅旧匿名流程值得刷新 token 重试; 密钥模式
                # 的 401 意味着 key/区域错误, 重试无意义
                if self.legacy_anonymous and (
                    "token" in str(e).lower()
                    or (
                        resp is not None
                        and getattr(resp, "status_code", None) in [401, 403]
                    )
                ):
                    try:
                        self._init_session()
                    except Exception as e:
                        logger.error(f"重新Failed to init Bing session: {str(e)}")

        return subtitle_chunk

    def _get_cache_key(self, chunk: List[SubtitleProcessData]) -> str:
        """生成缓存键"""
        class_name = self.__class__.__name__
        chunk_key = generate_cache_key(chunk)
        lang = self.target_language.value
        return f"{class_name}:{chunk_key}:{lang}"
