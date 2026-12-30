"""断句模块测试：验证逻辑（内容一致性/长度限制）、失败兜底"""

from types import SimpleNamespace

from videocaptioner.core.split.split_by_llm import _validate_split_result, split_by_llm


def _llm_response(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


class TestValidateSplitResult:
    def test_valid_cjk_split(self):
        """内容完整保留且长度合规 → 通过"""
        original = "今天天气不错我们去公园散步吧"
        split = ["今天天气不错", "我们去公园散步吧"]
        ok, err = _validate_split_result(
            original, split, max_word_count_cjk=10, max_word_count_english=20,
            text_is_cjk=True,
        )
        assert ok is True
        assert err == ""

    def test_empty_split_invalid(self):
        ok, err = _validate_split_result(
            "文本", [], max_word_count_cjk=10, max_word_count_english=10,
            text_is_cjk=True,
        )
        assert ok is False
        assert "No segments" in err

    def test_content_modified_invalid(self):
        """断句不应改动原文内容（相似度 < 0.96 触发拒绝）"""
        original = "今天天气不错我们去公园散步吧"
        split = ["今天天气不好", "我们去公园散步"]
        ok, err = _validate_split_result(
            original, split, max_word_count_cjk=10, max_word_count_english=20,
            text_is_cjk=True,
        )
        assert ok is False
        assert "Content modified" in err

    def test_length_violation_invalid(self):
        """单段超过中文字数上限 → 拒绝并要求继续拆分"""
        original = "今天天气不错我们去公园散步吧"
        split = [original]  # 14 字 > 10
        ok, err = _validate_split_result(
            original, split, max_word_count_cjk=10, max_word_count_english=20,
            text_is_cjk=True,
        )
        assert ok is False
        assert "Length violations" in err

    def test_valid_english_split(self):
        """英文按单词数校验"""
        original = "Hello world this is a test"
        split = ["Hello world", "this is a test"]
        ok, err = _validate_split_result(
            original, split, max_word_count_cjk=20, max_word_count_english=10,
            text_is_cjk=False,
        )
        assert ok is True

    def test_english_length_violation(self):
        original = "Hello world this is a test"
        split = ["Hello world this is a test"]  # 6 words > 3
        ok, err = _validate_split_result(
            original, split, max_word_count_cjk=20, max_word_count_english=3,
            text_is_cjk=False,
        )
        assert ok is False
        assert "Length violations" in err


class TestSplitByLlmFallback:
    def test_llm_error_returns_original(self, monkeypatch):
        """LLM 异常时应兜底返回原文本（不抛异常）"""

        def _raise(messages, model, temperature):
            raise RuntimeError("network down")

        monkeypatch.setattr("videocaptioner.core.agent_loop.base.call_llm", _raise)
        result = split_by_llm("今天天气不错")
        assert result == ["今天天气不错"]

    def test_successful_split(self, monkeypatch):
        """正常断句输出切分结果"""

        def _fake(messages, model, temperature):
            return _llm_response("今天天气不错<br>我们去公园散步吧")

        monkeypatch.setattr("videocaptioner.core.agent_loop.base.call_llm", _fake)
        result = split_by_llm(
            "今天天气不错我们去公园散步吧",
            max_word_count_cjk=10,
            max_word_count_english=20,
        )
        assert result == ["今天天气不错", "我们去公园散步吧"]

    def test_invalid_output_triggers_retry(self, monkeypatch):
        """首次输出不合格时携带反馈重试，第二次成功"""
        calls = {"n": 0}

        def _fake(messages, model, temperature):
            calls["n"] += 1
            if calls["n"] == 1:
                # 首轮内容被篡改 → 验证失败
                return _llm_response("今天天气不好<br>我们去公园散步")
            # 第二轮修正
            return _llm_response("今天天气不错<br>我们去公园散步吧")

        monkeypatch.setattr("videocaptioner.core.agent_loop.base.call_llm", _fake)
        result = split_by_llm(
            "今天天气不错我们去公园散步吧",
            max_word_count_cjk=10,
            max_word_count_english=20,
        )
        assert calls["n"] == 2
        assert result == ["今天天气不错", "我们去公园散步吧"]