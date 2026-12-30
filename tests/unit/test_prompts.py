"""提示词模块测试：变量替换、Enum 序列化、严格模式校验"""

import pytest

from videocaptioner.core.prompts import get_prompt, list_prompts, reload_cache
from videocaptioner.core.translate.types import TargetLanguage


class TestVariableSubstitution:
    def test_target_language_substitution(self):
        """${target_language} 应被替换为可读语言名"""
        prompt = get_prompt(
            "translate/standard",
            target_language=TargetLanguage.SIMPLIFIED_CHINESE,
            custom_prompt="",
        )
        assert "简体中文" in prompt
        assert "${target_language}" not in prompt

    def test_custom_prompt_substitution(self):
        """${custom_prompt} 应被替换为用户输入文本"""
        prompt = get_prompt(
            "translate/standard",
            target_language="英语",
            custom_prompt="人名表: 张三 -> Zhang San",
        )
        assert "人名表: 张三 -> Zhang San" in prompt
        assert "${custom_prompt}" not in prompt

    def test_enum_value_used_not_repr(self):
        """Enum 渲染时应使用 .value 而非 TargetLanguage.XXX 代码字样"""
        prompt = get_prompt(
            "translate/standard",
            target_language=TargetLanguage.ENGLISH,
            custom_prompt="",
        )
        assert "TargetLanguage." not in prompt
        assert "英语" in prompt

    def test_split_prompt_numeric_substitution(self):
        """断句提示词的数字参数应被正确替换"""
        prompt = get_prompt(
            "split/sentence",
            max_word_count_cjk=28,
            max_word_count_english=20,
        )
        assert "28" in prompt
        assert "20" in prompt

    def test_single_prompt_source_text(self):
        """单条翻译提示词的 ${source_text} 应被替换"""
        prompt = get_prompt(
            "translate/single",
            target_language="简体中文",
            custom_prompt="",
            source_text="Hello world",
        )
        assert "Hello world" in prompt
        assert "${source_text}" not in prompt


class TestStrictMode:
    def test_missing_variable_raises_in_strict_mode(self, monkeypatch):
        """PROMPT_STRICT=1 时, 模板变量缺失应抛出 ValueError"""
        monkeypatch.setenv("PROMPT_STRICT", "1")
        with pytest.raises(ValueError, match="unsubstituted"):
            # 故意不传 custom_prompt
            get_prompt("translate/standard", target_language="简体中文")

    def test_no_raise_when_strict_disabled(self, monkeypatch):
        """非严格模式下缺失变量静默保留（生产容错行为）"""
        monkeypatch.setenv("PROMPT_STRICT", "0")
        prompt = get_prompt("translate/standard", target_language="简体中文")
        assert "${custom_prompt}" in prompt

    def test_strict_mode_passes_with_all_vars(self, monkeypatch):
        """严格模式下所有变量齐全时应正常通过"""
        monkeypatch.setenv("PROMPT_STRICT", "1")
        prompt = get_prompt(
            "translate/standard",
            target_language="简体中文",
            custom_prompt="术语",
        )
        assert isinstance(prompt, str)
        assert len(prompt) > 0


class TestPromptFiles:
    def test_list_prompts_includes_expected(self):
        """list_prompts 应包含所有核心提示词路径"""
        prompts = list_prompts()
        for expected in (
            "translate/standard",
            "translate/reflect",
            "translate/single",
            "optimize/subtitle",
            "split/sentence",
        ):
            assert expected in prompts, f"缺少提示词: {expected}"

    def test_missing_prompt_file_raises(self):
        """不存在的提示词路径应抛出 FileNotFoundError"""
        with pytest.raises(FileNotFoundError):
            get_prompt("not/exist/path")

    def test_reload_cache_does_not_crash(self):
        """reload_cache 应可安全调用（热重载支持）"""
        reload_cache()
        prompt = get_prompt("split/sentence", max_word_count_cjk=18, max_word_count_english=12)
        assert len(prompt) > 0