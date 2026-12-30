"""JSON 解析与修复工具模块

统一 Agent Loop 中的 JSON 提取、修复逻辑，避免重复代码。
"""

import re
from typing import Any

import json_repair


def extract_json(text: str) -> Any:
    """从文本中提取并解析 JSON。

    支持场景：
    1. 纯 JSON 文本
    2. Markdown 代码块包裹的 JSON (```json ... ```)
    3. 说明文字混杂的 JSON (提取最外层大括号/方括号内容)
    4. json_repair 可修复的不规范 JSON (单引号、尾随逗号等)

    Args:
        text: 可能包含 JSON 的文本

    Returns:
        解析后的 Python 对象 (dict/list/primitive)

    Raises:
        ValueError: 无法提取有效 JSON
    """
    if not text or not text.strip():
        raise ValueError("输入文本为空")

    # 1. 直接尝试 json_repair 解析（处理单引号、尾随逗号等）
    try:
        return json_repair.loads(text)
    except Exception:
        pass

    # 2. 尝试提取 Markdown 代码块中的 JSON
    codeblock_match = re.search(
        r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    if codeblock_match:
        try:
            return json_repair.loads(codeblock_match.group(1))
        except Exception:
            pass

    # 3. 提取最外层大括号 {} 或方括号 [] 内容
    for pattern in [r"\{.*\}", r"\[.*\]"]:
        match = re.search(pattern, text, re.DOTALL)
        if match:
            try:
                return json_repair.loads(match.group(0))
            except Exception:
                continue

    raise ValueError(f"无法从文本中提取有效 JSON: {text[:200]}...")


def repair_loads(text: str) -> Any:
    """直接使用 json_repair 解析，失败抛出异常。

    适用于已知文本为 JSON 格式但可能不规范的场景。

    Args:
        text: JSON 文本

    Returns:
        解析后的 Python 对象

    Raises:
        ValueError: 解析失败
    """
    try:
        return json_repair.loads(text)
    except Exception as e:
        raise ValueError(f"JSON 解析失败: {e}")


def safe_dumps(obj: Any, ensure_ascii: bool = False, indent: int = None) -> str:
    """安全的 JSON 序列化，处理不可序列化对象。

    Args:
        obj: 要序列化的对象
        ensure_ascii: 是否转义非 ASCII 字符
        indent: 缩进空格数

    Returns:
        JSON 字符串
    """
    def default_serializer(o):
        if hasattr(o, '__dict__'):
            return o.__dict__
        return str(o)

    return json_repair.dumps(obj, ensure_ascii=ensure_ascii, indent=indent, default=default_serializer)
