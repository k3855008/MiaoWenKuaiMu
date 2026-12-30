"""Agent Loop 基类测试：循环控制、反馈重试、JSON 提取"""

from types import SimpleNamespace

import pytest

from videocaptioner.core.agent_loop import BaseAgentLoop
from videocaptioner.core.utils.json_utils import extract_json


def _llm_response(content: str):
    """构造与 openai 响应结构兼容的假响应对象"""
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


class _FakeLoop(BaseAgentLoop):
    """测试用最小实现：响应序列由构造参数控制"""

    def __init__(self, responses, max_steps=3):
        super().__init__(model="fake-model", max_steps=max_steps, temperature=0.1)
        self._responses = list(responses)
        self.call_count = 0
        self.seen_messages = []

    def build_messages(self, input_data):
        return [{"role": "user", "content": str(input_data)}]

    def parse_response(self, text):
        import json

        return json.loads(text)

    def validate(self, input_data, response):
        ok = isinstance(response, dict) and response.get("ok") is True
        return (ok, "missing ok=true" if not ok else "")


@pytest.fixture
def patch_call_llm(monkeypatch):
    """替换 BaseAgentLoop 模块内的 call_llm，记录调用并返回预设响应"""

    def _patch(loop: _FakeLoop):
        def fake_call_llm(messages, model, temperature):
            loop.call_count += 1
            loop.seen_messages.append(list(messages))
            content = loop._responses.pop(0)
            return _llm_response(content)

        monkeypatch.setattr("videocaptioner.core.agent_loop.base.call_llm", fake_call_llm)

    return _patch


class TestAgentLoopFlow:
    def test_valid_first_response(self, patch_call_llm):
        """首次响应合法时应立即返回，只调用一次 LLM"""
        loop = _FakeLoop(['{"ok": true, "value": 1}'])
        patch_call_llm(loop)
        result = loop.run("input")
        assert result == {"ok": True, "value": 1}
        assert loop.call_count == 1

    def test_retry_after_invalid_then_valid(self, patch_call_llm):
        """验证失败后应携带反馈重试，第二轮成功"""
        loop = _FakeLoop(['{"ok": false}', '{"ok": true}'])
        patch_call_llm(loop)
        result = loop.run("input")
        assert result == {"ok": True}
        assert loop.call_count == 2
        # 第二轮消息中应包含错误反馈
        second_round_messages = loop.seen_messages[1]
        assert any("missing ok=true" in m["content"] for m in second_round_messages)

    def test_max_steps_reached_returns_last(self, patch_call_llm):
        """始终验证失败时，达到 max_steps 后返回最后一次结果"""
        loop = _FakeLoop(['{"ok": false}'] * 3, max_steps=3)
        patch_call_llm(loop)
        result = loop.run("input")
        assert result == {"ok": False}
        assert loop.call_count == 3

    def test_empty_response_raises(self, patch_call_llm):
        """LLM 返回空内容时应抛出 ValueError"""
        loop = _FakeLoop([""])
        patch_call_llm(loop)
        with pytest.raises(ValueError, match="空结果"):
            loop.run("input")

    def test_feedback_appended_in_order(self, patch_call_llm):
        """反馈应追加为 assistant + user 两条消息"""
        loop = _FakeLoop(['{"ok": false}', '{"ok": true}'])
        patch_call_llm(loop)
        loop.run("input")
        messages = loop.seen_messages[1]
        roles = [m["role"] for m in messages]
        assert roles == ["user", "assistant", "user"]


class TestJsonExtraction:
    def test_plain_json(self):
        assert extract_json('{"a": 1}') == {"a": 1}

    def test_json_with_surrounding_text(self):
        """说明文字混杂时提取最外层大括号"""
        text = 'Here is the translation result: {"0": "你好"} Hope it helps.'
        result = extract_json(text)
        assert result == {"0": "你好"}

    def test_json_in_codeblock(self):
        """Markdown 代码块包裹的 JSON"""
        text = '```json\n{"a": 1, "b": 2}\n```'
        result = extract_json(text)
        assert result == {"a": 1, "b": 2}

    def test_json_array(self):
        """数组同样支持"""
        assert extract_json("[1, 2, 3]") == [1, 2, 3]

    def test_plain_text_lenient_fallback(self):
        """非 JSON 文本: json_repair 宽松修复语义, 不抛异常且返回非 dict/list。

        类型校验由 Agent Loop 的 validate 层负责（非 dict 会触发反馈重试），
        因此 extract_json 本身不做强类型约束。
        """
        result = extract_json("完全不是 JSON 的普通文本")
        assert not isinstance(result, (dict, list))

    def test_empty_text_raises(self):
        with pytest.raises(ValueError):
            extract_json("")