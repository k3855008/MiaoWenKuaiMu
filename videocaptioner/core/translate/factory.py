"""翻译器工厂"""

from typing import Callable, Optional

from videocaptioner.core.translate.baidu_translator import BaiduTranslator
from videocaptioner.core.translate.base import BaseTranslator
from videocaptioner.core.translate.bing_translator import BingTranslator
from videocaptioner.core.translate.deeplx_translator import DeepLXTranslator
from videocaptioner.core.translate.google_translator import GoogleTranslator
from videocaptioner.core.translate.llm_translator import LLMTranslator
from videocaptioner.core.translate.tencent_translator import TencentTranslator
from videocaptioner.core.translate.types import TargetLanguage, TranslatorType
from videocaptioner.core.utils.logger import setup_logger

logger = setup_logger("translator_factory")


class TranslatorFactory:
    """翻译器工厂类"""

    @staticmethod
    def create_translator(
        translator_type: TranslatorType,
        thread_num: int = 5,
        batch_num: int = 10,
        target_language: Optional[TargetLanguage] = None,
        model: str = "gpt-4o-mini",
        custom_prompt: str = "",
        is_reflect: bool = False,
        update_callback: Optional[Callable] = None,
        bing_api_key: str = "",
        bing_api_base: str = "",
        bing_region: str = "",
        baidu_app_id: str = "",
        baidu_secret_key: str = "",
        tencent_secret_id: str = "",
        tencent_secret_key: str = "",
    ) -> BaseTranslator:
        """创建翻译器实例"""
        try:
            # 如果没有指定目标语言，使用默认值
            if target_language is None:
                target_language = TargetLanguage.SIMPLIFIED_CHINESE

            if translator_type == TranslatorType.OPENAI:
                return LLMTranslator(
                    thread_num=thread_num,
                    batch_num=batch_num,
                    target_language=target_language,
                    model=model,
                    custom_prompt=custom_prompt,
                    is_reflect=is_reflect,
                    update_callback=update_callback,
                )
            elif translator_type == TranslatorType.GOOGLE:
                batch_num = 5
                return GoogleTranslator(
                    thread_num=thread_num,
                    batch_num=batch_num,
                    target_language=target_language,
                    timeout=20,
                    update_callback=update_callback,
                )
            elif translator_type == TranslatorType.BING:
                batch_num = 10
                return BingTranslator(
                    thread_num=thread_num,
                    batch_num=batch_num,
                    target_language=target_language,
                    update_callback=update_callback,
                    api_key=bing_api_key,
                    api_base=bing_api_base,
                    region=bing_region,
                )
            elif translator_type == TranslatorType.DEEPLX:
                batch_num = 5
                return DeepLXTranslator(
                    thread_num=thread_num,
                    batch_num=batch_num,
                    target_language=target_language,
                    timeout=20,
                    update_callback=update_callback,
                )
            elif translator_type == TranslatorType.BAIDU:
                # 百度 QPS 有限(普通版 1 / 高级版 10), 批内合并多行请求
                batch_num = 15
                return BaiduTranslator(
                    thread_num=thread_num,
                    batch_num=batch_num,
                    target_language=target_language,
                    update_callback=update_callback,
                    app_id=baidu_app_id,
                    secret_key=baidu_secret_key,
                )
            elif translator_type == TranslatorType.TENCENT:
                # 腾讯批量接口单次最多 25 条
                batch_num = 25
                return TencentTranslator(
                    thread_num=thread_num,
                    batch_num=batch_num,
                    target_language=target_language,
                    update_callback=update_callback,
                    secret_id=tencent_secret_id,
                    secret_key=tencent_secret_key,
                )
            # 未知类型显式报错: 静默返回 None 会让调用方在别处才炸出
            # 难以定位的 AttributeError
            raise ValueError(f"未知的翻译服务类型: {translator_type}")
        except Exception as e:
            logger.error(f"Failed to create translator: {str(e)}")
            raise
