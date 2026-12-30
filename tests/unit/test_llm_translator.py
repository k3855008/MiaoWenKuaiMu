"""LLM 翻译器测试：响应验证、Riva 报错、语言校验、缓存键因子

所有测试均不发起网络请求（验证/报错逻辑在网络调用之前执行）。
"""

import pytest

from videocaptioner.core.entities import SubtitleProcessData
from videocaptioner.core.translate.llm_translator import (
    LLMTranslator,
    _TranslatorAgentLoop,
    _get_prompt_fingerprint,
)
from videocaptioner.core.translate.types import TargetLanguage


def _make_translator(model="gpt-4o-mini", target=TargetLanguage.SIMPLIFIED_CHINESE,
                     custom_prompt="", is_reflect=False):
    return LLMTranslator(
        thread_num=1,
        batch_num=10,
        target_language=target,
        model=model,
        custom_prompt=custom_prompt,
        is_reflect=is_reflect,
        update_callback=None,
    )


def _make_loop(subtitle_dict, is_reflect=False, is_riva=False):
    return _TranslatorAgentLoop(
        model="fake",
        system_prompt="system",
        subtitle_dict=subtitle_dict,
        target_language=TargetLanguage.SIMPLIFIED_CHINESE,
        is_riva=is_riva,
        is_reflect=is_reflect,
        temperature=0.3,
    )


class TestValidateResponse:
    def test_valid_dict(self):
        loop = _make_loop({"1": "hello", "2": "world"})
        ok, err = loop.validate({}, {"1": "你好", "2": "世界"})
        assert ok is True
        assert err == ""

    def test_not_a_dict(self):
        loop = _make_loop({"1": "hello"})
        ok, err = loop.validate({}, ["not", "a", "dict"])
        assert ok is False
        assert "dict" in err

    def test_missing_keys(self):
        loop = _make_loop({"1": "a", "2": "b"})
        ok, err = loop.validate({}, {"1": "译文"})
        assert ok is False
        assert "Missing keys" in err

    def test_extra_keys(self):
        loop = _make_loop({"1": "a"})
        ok, err = loop.validate({}, {"1": "译文", "99": "多余"})
        assert ok is False
        assert "Extra keys" in err

    def test_reflect_requires_nested_dict(self):
        loop = _make_loop({"1": "hello"}, is_reflect=True)
        ok, err = loop.validate({}, {"1": "直接字符串"})
        assert ok is False
        assert "native_translation" in err

    def test_reflect_missing_native_translation(self):
        loop = _make_loop({"1": "hello"}, is_reflect=True)
        ok, err = loop.validate({}, {"1": {"initial_translation": "hello"}})
        assert ok is False
        assert "native_translation" in err

    def test_reflect_valid_structure(self):
        loop = _make_loop({"1": "hello"}, is_reflect=True)
        ok, err = loop.validate(
            {},
            {"1": {"initial_translation": "你好", "reflection": "...", "native_translation": "你好呀"}},
        )
        assert ok is True


class TestRivaModel:
    def test_riva_detection(self):
        t = _make_translator(model="nvidia/riva-translate-4b-instruct-v2")
        assert t.is_riva is True
        assert t.riva_lang_pair == "en-zh-cn"

    def test_unsupported_language_raises(self):
        """Riva 不支持的目标语言应抛出明确 ValueError（而非静默保留原文）"""
        t = _make_translator(
            model="nvidia/riva-translate-4b-instruct-v2",
            target=TargetLanguage.HEBREW,
        )
        chunk = [SubtitleProcessData(index=1, original_text="hello")]
        with pytest.raises(ValueError, match="Riva"):
            t._translate_chunk(chunk)

    def test_non_riva_model(self):
        t = _make_translator(model="gpt-4o-mini")
        assert t.is_riva is False
        assert t.riva_lang_pair is None


class TestOutputLanguageCheck:
    def test_mostly_cjk_passes(self):
        t = _make_translator(target=TargetLanguage.SIMPLIFIED_CHINESE)
        assert t._check_output_language(["你好世界", "这是译文", "测试内容"]) is True

    def test_mostly_english_fails_for_chinese_target(self):
        """中文目标但输出英文 → 校验失败（触发逐条降级）"""
        t = _make_translator(target=TargetLanguage.SIMPLIFIED_CHINESE)
        assert t._check_output_language(["Hello world", "This is English"]) is False

    def test_non_chinese_target_always_passes(self):
        """非中文目标不做校验（语言判定不可靠）"""
        t = _make_translator(target=TargetLanguage.ENGLISH)
        assert t._check_output_language(["任意内容", "any content"]) is True

    def test_empty_samples_fails(self):
        t = _make_translator(target=TargetLanguage.SIMPLIFIED_CHINESE)
        assert t._check_output_language(["", "   "]) is False


class TestCacheKeyFactors:
    def test_custom_prompt_changes_key(self):
        chunk = [SubtitleProcessData(index=1, original_text="hello")]
        t1 = _make_translator(custom_prompt="")
        t2 = _make_translator(custom_prompt="术语表")
        assert t1._get_cache_key(chunk) != t2._get_cache_key(chunk)

    def test_is_reflect_changes_key(self):
        chunk = [SubtitleProcessData(index=1, original_text="hello")]
        t1 = _make_translator(is_reflect=False)
        t2 = _make_translator(is_reflect=True)
        assert t1._get_cache_key(chunk) != t2._get_cache_key(chunk)

    def test_same_config_same_key(self):
        chunk = [SubtitleProcessData(index=1, original_text="hello")]
        t1 = _make_translator()
        t2 = _make_translator()
        assert t1._get_cache_key(chunk) == t2._get_cache_key(chunk)

    def test_key_contains_prompt_fingerprint(self):
        """缓存键应包含提示词指纹版本（T7: 替代手写 v4）"""
        chunk = [SubtitleProcessData(index=1, original_text="hello")]
        key = _make_translator()._get_cache_key(chunk)
        assert f":v{_get_prompt_fingerprint()}:" in key

    def test_different_text_different_key(self):
        t = _make_translator()
        k1 = t._get_cache_key([SubtitleProcessData(index=1, original_text="hello")])
        k2 = t._get_cache_key([SubtitleProcessData(index=1, original_text="world")])
        assert k1 != k2


class TestClassStructure:
    """回归测试：T1 重构曾把方法误移入辅助类，导致缓存键静默回退到基类"""

    def test_llm_translator_owns_key_methods(self):
        for name in ("_translate_chunk_single", "_get_cache_key", "_check_output_language"):
            assert name in LLMTranslator.__dict__, f"LLMTranslator 缺少 {name}"

    def test_helper_loop_does_not_own_translator_methods(self):
        for name in ("_translate_chunk_single", "_get_cache_key"):
            assert name not in _TranslatorAgentLoop.__dict__, f"辅助类不应包含 {name}"