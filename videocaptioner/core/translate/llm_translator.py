"""LLM 翻译器（使用 OpenAI）"""

import functools
import hashlib
import json
from typing import Any, Callable, Dict, List, Optional, Tuple

from videocaptioner.core.agent_loop import BaseAgentLoop
from videocaptioner.core.constants import (
    CJK_RATIO_THRESHOLD,
    MAX_AGENT_STEPS,
    TEMPERATURE_RIVA,
    TEMPERATURE_TRANSLATE_REFLECT,
    TEMPERATURE_TRANSLATE_SINGLE,
    TEMPERATURE_TRANSLATE_STANDARD,
)
from videocaptioner.core.llm import call_llm
from videocaptioner.core.prompts import get_prompt
from videocaptioner.core.translate.base import BaseTranslator, SubtitleProcessData, logger
from videocaptioner.core.translate.types import (
    RIVA_LANG_PAIR_MAP,
    TargetLanguage,
    get_riva_lang_pair,
    is_riva_model,
)
from videocaptioner.core.utils.cache import generate_cache_key
from videocaptioner.core.utils.json_utils import extract_json
from videocaptioner.core.utils.text_utils import strip_unbalanced_quotes

# 影响译文的翻译提示词文件（用于缓存版本指纹推导）
_TRANSLATE_PROMPT_FILES = (
    "translate/standard",
    "translate/reflect",
    "translate/single",
)


@functools.lru_cache(maxsize=1)
def _get_prompt_fingerprint() -> str:
    """根据翻译提示词文件内容自动推导缓存版本指纹。

    提示词文件变更（措辞/格式/示例调整）后指纹自动变化，旧译文缓存
    随之失效 —— 取代此前手写的 "v4" 版本号（手写版本号无法感知
    .md 文件修改，改提示词后仍会命中旧缓存）。

    Returns:
        8 位十六进制指纹
    """
    from videocaptioner.core.prompts import _load_prompt_file

    h = hashlib.sha256()
    for name in _TRANSLATE_PROMPT_FILES:
        try:
            h.update(_load_prompt_file(name).encode("utf-8"))
        except FileNotFoundError:
            # 提示词文件缺失不阻断缓存键生成（get_prompt 调用时才会真正报错）
            h.update(name.encode("utf-8"))
    return h.hexdigest()[:8]


class LLMTranslator(BaseTranslator):
    """LLM 翻译器（OpenAI兼容API）"""

    def __init__(
        self,
        thread_num: int,
        batch_num: int,
        target_language: TargetLanguage,
        model: str,
        custom_prompt: str,
        is_reflect: bool,
        update_callback: Optional[Callable],
    ):
        super().__init__(
            thread_num=thread_num,
            batch_num=batch_num,
            target_language=target_language,
            update_callback=update_callback,
        )

        self.model = model
        self.custom_prompt = custom_prompt
        self.is_reflect = is_reflect

        # NVIDIA Riva 专用翻译模型检测: 该类模型是纯 NMT 模型, 仅在
        # system=语言对标签(如 en-zh-cn)的官方格式下正常工作, 见
        # https://docs.api.nvidia.com/nim/reference/nvidia-riva-translate-4b-instruct-v2
        self.is_riva = is_riva_model(model)
        self.riva_lang_pair = (
            get_riva_lang_pair(target_language) if self.is_riva else None
        )

    def _translate_chunk(
        self, subtitle_chunk: List[SubtitleProcessData]
    ) -> List[SubtitleProcessData]:
        """翻译字幕块"""
        logger.debug(
            f"[+]正在翻译字幕: {subtitle_chunk[0].index} - {subtitle_chunk[-1].index}"
        )

        # 转换为字典格式用于API调用
        subtitle_dict = {str(data.index): data.original_text for data in subtitle_chunk}

        # 获取提示词
        if self.is_riva:
            # Riva 专用通道: system 只放语言对标签, 不走 standard/reflect
            # 提示词, 也忽略 custom_prompt(标签里放不进额外指令)。目标
            # 语言不受支持时抛出异常，避免静默保留原文让用户误以为翻译成功。
            if self.riva_lang_pair is None:
                supported = ", ".join(
                    sorted(lang.value for lang in RIVA_LANG_PAIR_MAP)
                )
                raise ValueError(
                    f"Riva 专用翻译模型 ({self.model}) 仅支持英语与其他语言互译，"
                    f"不支持目标语言: {self.target_language.value}。\n"
                    f"支持的目标语言: {supported}\n"
                    f"请切换到其他翻译服务 (如 LLM 大模型翻译、DeepLx、Bing、Google) "
                    f"或选择支持的目标语言。"
                )
            prompt = self.riva_lang_pair
            temperature = TEMPERATURE_RIVA
        elif self.is_reflect:
            prompt = get_prompt(
                "translate/reflect",
                target_language=self.target_language,
                custom_prompt=self.custom_prompt,
            )
            temperature = TEMPERATURE_TRANSLATE_REFLECT
        else:
            prompt = get_prompt(
                "translate/standard",
                target_language=self.target_language,
                custom_prompt=self.custom_prompt,
            )
            temperature = TEMPERATURE_TRANSLATE_STANDARD

        import openai  # 延迟导入（启动提速），需在 try 之前以便 except 子句可用

        try:
            # 使用 Agent Loop 进行翻译，自动验证和修正
            agent = _TranslatorAgentLoop(
                model=self.model,
                system_prompt=prompt,
                subtitle_dict=subtitle_dict,
                target_language=self.target_language,
                is_riva=self.is_riva,
                is_reflect=self.is_reflect,
                temperature=temperature,
            )
            result_dict = agent.run(subtitle_dict)

            # 处理反思翻译模式的结果
            if self.is_reflect and isinstance(result_dict, dict):
                processed_result = {
                    k: f"{v.get('native_translation', v) if isinstance(v, dict) else v}"
                    for k, v in result_dict.items()
                }
            elif isinstance(result_dict, dict):
                processed_result = {k: f"{v}" for k, v in result_dict.items()}
            else:
                # 模型可能返回 JSON 数组或纯文本而非字典, 直接 items() 会抛
                # AttributeError 导致整块失败, 此处先降级为逐条翻译。
                logger.warning(
                    f"批量翻译返回的不是 JSON 对象({type(result_dict).__name__}), 降级为逐条翻译"
                )
                return self._translate_chunk_single(subtitle_chunk)

            # 校验译文语言: 部分翻译模型(实测 nvidia/riva-translate-4b)在批量
            # JSON 格式下会输出错误语种(稳定复现为丹麦语), 但换成单条白话
            # 提示词可正常输出目标语言。语言不符时降级为逐条翻译, 避免出现
            # "进度100%但译文不是目标语言"的情况。
            if not self._check_output_language(list(processed_result.values())):
                logger.warning(
                    f"批量翻译输出语言与目标({self.target_language.value})不符, 降级为逐条翻译"
                )
                return self._translate_chunk_single(subtitle_chunk)

            # 将结果填充回SubtitleProcessData
            # strip_unbalanced_quotes: 小模型常输出只有半边的引号（如 '。"'），
            # 出译文时清理首尾不成对引号；成对引号是正常引用，不动
            for data in subtitle_chunk:
                data.translated_text = strip_unbalanced_quotes(
                    processed_result.get(str(data.index), data.original_text)
                )
            return subtitle_chunk
        except openai.RateLimitError as e:
            logger.error(f"OpenAI Rate Limit Error: {str(e)}")
            raise
        except openai.AuthenticationError as e:
            logger.error(f"OpenAI Authentication Error: {str(e)}")
            raise
        except openai.NotFoundError as e:
            logger.error(f"OpenAI NotFound Error: {str(e)}")
            raise
        except Exception as e:
            logger.error(f"LLM translation error: {e}")
            raise

    def _check_output_language(self, translated_texts: List[str]) -> bool:
        """校验译文是否为目标语言。

        仅对中文目标做校验(最常见且弱模型最易出错): 若绝大多数译文都不含
        中日韩字符, 判定模型未按目标语言输出。返回 True 表示通过。
        """
        target = self.target_language.value
        if "中文" not in target:
            return True

        samples = [t for t in translated_texts if t and t.strip()]
        if not samples:
            return False

        from videocaptioner.core.utils.text_utils import is_mainly_cjk

        cjk_count = sum(1 for t in samples if is_mainly_cjk(t))
        return cjk_count / len(samples) >= CJK_RATIO_THRESHOLD

    def _translate_chunk_single(
        self, subtitle_chunk: List[SubtitleProcessData]
    ) -> List[SubtitleProcessData]:
        """单条翻译模式

        用于批量 JSON 格式失效时的降级路径。通用模型使用完整提示词模板，
        包含指南、术语表、输出格式；Riva 专用模型则严格保持官方格式
        (system=语言对标签, user=纯文本)。
        """
        if self.is_riva:
            if self.riva_lang_pair is None:
                supported = ", ".join(
                    sorted(lang.value for lang in RIVA_LANG_PAIR_MAP)
                )
                raise ValueError(
                    f"Riva 专用翻译模型 ({self.model}) 仅支持英语与其他语言互译，"
                    f"不支持目标语言: {self.target_language.value}。\n"
                    f"支持的目标语言: {supported}\n"
                    f"请切换到其他翻译服务 (如 LLM 大模型翻译、DeepLx、Bing、Google) "
                    f"或选择支持的目标语言。"
                )
            single_prompt = self.riva_lang_pair
            temperature = TEMPERATURE_RIVA
        else:
            # 非 Riva 模型：使用完整模板，注入源文本与自定义术语
            temperature = TEMPERATURE_TRANSLATE_SINGLE  # 与 standard 模式一致，降低幻译风险

        for data in subtitle_chunk:
            try:
                if self.is_riva:
                    # Riva 官方格式：system=语言对标签，user=纯文本
                    user_content = data.original_text
                    system_prompt = single_prompt
                else:
                    # 通用模型：system=完整提示词模板，user=仅源文本
                    system_prompt = get_prompt(
                        "translate/single",
                        target_language=self.target_language,
                        custom_prompt=self.custom_prompt,
                        source_text=data.original_text,
                    )
                    user_content = data.original_text

                response = call_llm(
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_content},
                    ],
                    model=self.model,
                    temperature=temperature,
                )
                translated_text = response.choices[0].message.content.strip()
                data.translated_text = strip_unbalanced_quotes(translated_text)
                # 逐条上报进度: 整块翻完才回调会让界面长时间无变化, 看起来像卡死。
                # 标记已逐条上报, _safe_translate_chunk 不再整块重复回调（防进度双倍）
                self._itemwise_reported = True
                if self.update_callback:
                    self.update_callback([data])
            except Exception as e:
                logger.error(f"Single item translation failed {data.index}: {str(e)}")

        return subtitle_chunk

    def _get_cache_key(self, chunk: List[SubtitleProcessData]) -> str:
        """生成缓存键"""
        class_name = self.__class__.__name__
        chunk_key = generate_cache_key(chunk)
        lang = self.target_language.value
        model = self.model
        # custom_prompt / 反思开关会改变译文，必须纳入缓存键；否则换了提示词
        # 或开/关反思后仍命中旧译文。哈希取前缀，控制键长。
        variant = hashlib.sha256(
            f"{self.custom_prompt}|{self.is_reflect}".encode("utf-8")
        ).hexdigest()[:12]
        # 缓存版本 = 翻译提示词文件内容指纹（自动推导）。
        # 提示词改动后指纹变化 → 旧缓存自动失效，无需手动升版本号
        # （此前手写 "v4" 的缺陷: 改 prompt .md 后旧缓存仍然命中）。
        return (
            f"{class_name}:v{_get_prompt_fingerprint()}:"
            f"{chunk_key}:{lang}:{model}:{variant}"
        )


class _TranslatorAgentLoop(BaseAgentLoop[Dict[str, str], Dict[str, str]]):
    """翻译专用 Agent Loop：继承统一基类"""

    def __init__(
        self,
        model: str,
        system_prompt: str,
        subtitle_dict: Dict[str, str],
        target_language: TargetLanguage,
        is_riva: bool,
        is_reflect: bool,
        temperature: float,
    ):
        super().__init__(model=model, max_steps=MAX_AGENT_STEPS, temperature=temperature)
        self.system_prompt = system_prompt
        self.subtitle_dict = subtitle_dict
        self.target_language = target_language
        self.is_riva = is_riva
        self.is_reflect = is_reflect

    def build_messages(self, input_data: Dict[str, str]) -> List[Dict[str, str]]:
        if self.is_riva:
            user_content = json.dumps(self.subtitle_dict, ensure_ascii=False)
        else:
            user_content = (
                f"Translate into {self.target_language.value}:\n"
                f"{json.dumps(self.subtitle_dict, ensure_ascii=False)}"
            )
        return [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": user_content},
        ]

    def parse_response(self, response_text: str) -> Dict[str, str]:
        return extract_json(response_text)

    def validate(self, input_data: Dict[str, str], response: Any) -> Tuple[bool, str]:
        if not isinstance(response, dict):
            return (
                False,
                f"Output must be a dict, got {type(response).__name__}. Use format: {{'0': 'text', '1': 'text'}}",
            )

        expected_keys = set(self.subtitle_dict.keys())
        actual_keys = set(response.keys())

        def sort_keys(keys):
            return sorted(keys, key=lambda x: int(x) if x.isdigit() else x)

        # 检查键是否匹配
        if expected_keys != actual_keys:
            missing = expected_keys - actual_keys
            extra = actual_keys - expected_keys
            error_parts = []

            if missing:
                error_parts.append(
                    f"Missing keys {sort_keys(missing)} - you must translate these items"
                )
            if extra:
                error_parts.append(
                    f"Extra keys {sort_keys(extra)} - these keys are not in input, remove them"
                )

            return (False, "; ".join(error_parts))

        # 如果是反思模式，检查嵌套结构
        if self.is_reflect:
            for key, value in response.items():
                if not isinstance(value, dict):
                    return (
                        False,
                        f"Key '{key}': value must be a dict with 'native_translation' field. Got {type(value).__name__}.",
                    )

                if "native_translation" not in value:
                    available_keys = list(value.keys())
                    return (
                        False,
                        f"Key '{key}': missing 'native_translation' field. Found keys: {available_keys}. Must include 'native_translation'.",
                    )

        return True, ""
