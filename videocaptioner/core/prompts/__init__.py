"""提示词管理模块

All提示词以 Markdown 文件形式存储，支持模板变量替换。

使用示例:
    from videocaptioner.core.prompts import get_prompt

    # 加载提示词
    prompt = get_prompt("split/semantic")

    # 带参数替换
    prompt = get_prompt("split/semantic", max_word_count_cjk=18)
    prompt = get_prompt("translate/reflect", target_language="简体中文")
"""

import functools
import os
import re
from pathlib import Path
from string import Template

PROMPTS_DIR = Path(__file__).parent

# 匹配 ${variable} 或 $variable 格式的模板变量
_TEMPLATE_VAR_RE = re.compile(r"\$\{?([a-zA-Z_][a-zA-Z0-9_]*)\}?")


def _is_strict_mode() -> bool:
    """检查是否启用严格模式（运行时检查环境变量）"""
    return os.getenv("PROMPT_STRICT", "0") == "1"


@functools.lru_cache(maxsize=32)
def _load_prompt_file(prompt_path: str) -> str:
    """从文件加载提示词（带LRU缓存）

    Args:
        prompt_path: 提示词相对路径，如 "split/semantic"

    Returns:
        提示词原始文本

    Raises:
        FileNotFoundError: 提示词文件不存在
    """
    file_path = PROMPTS_DIR / f"{prompt_path}.md"

    if not file_path.exists():
        raise FileNotFoundError(
            f"Prompt file not found: {prompt_path}.md\n"
            f"Expected location: {file_path}"
        )

    return file_path.read_text(encoding="utf-8")


def _check_unsubstituted_variables(prompt_path: str, result: str, provided_vars: set) -> None:
    """检查模板中是否有未被替换的变量（严格模式下）

    Args:
        prompt_path: 提示词路径（用于错误定位）
        result: 替换后的提示词文本
        provided_vars: 已提供的变量名集合
    """
    if not _is_strict_mode():
        return

    # 查找结果中残留的 ${var} 或 $var 模式
    unsubstituted = _TEMPLATE_VAR_RE.findall(result)
    if unsubstituted:
        # 过滤掉已提供的变量（safe_substitute 已替换）
        missing = [v for v in unsubstituted if v not in provided_vars]
        if missing:
            raise ValueError(
                f"Prompt '{prompt_path}' contains unsubstituted variables: {missing}. "
                f"Provided vars: {sorted(provided_vars)}. "
                f"Check for typos in template or missing kwargs in get_prompt() call."
            )


def get_prompt(prompt_path: str, **kwargs) -> str:
    """获取提示词并进行变量替换

    Args:
        prompt_path: 提示词路径，如 "split/semantic", "optimize/subtitle"
        **kwargs: 模板变量，用于替换提示词中的 $variable 或 ${variable}

    Returns:
        处理后的提示词文本

    Examples:
        >>> get_prompt("split/semantic")
        >>> get_prompt("split/semantic", max_word_count_cjk=18, max_word_count_english=12)
        >>> get_prompt("translate/reflect", target_language="简体中文", custom_prompt="保持术语")

    Raises:
        ValueError: 严格模式下检测到未替换的模板变量
    """
    # 加载原始提示词
    raw_prompt = _load_prompt_file(prompt_path)

    # 如果没有参数，直接返回（但仍检查是否有硬编码变量）
    if not kwargs:
        _check_unsubstituted_variables(prompt_path, raw_prompt, set())
        return raw_prompt

    # 枚举值(如 TargetLanguage)渲染进模板会变成 "TargetLanguage.SIMPLIFIED_CHINESE"
    # 这类代码字样, 小模型无法理解目标语言, 统一转为可读的枚举值字符串。
    from enum import Enum

    kwargs = {
        k: (v.value if isinstance(v, Enum) else v) for k, v in kwargs.items()
    }

    # 使用 Template 进行变量替换
    template = Template(raw_prompt)
    result = template.safe_substitute(**kwargs)

    # 严格模式：检测未被替换的变量（拼写错误、漏传参数等）
    _check_unsubstituted_variables(prompt_path, result, set(kwargs.keys()))

    return result


def list_prompts() -> list[str]:
    """列出All可用的提示词路径

    Returns:
        提示词路径列表，如 ["split/semantic", "optimize/subtitle"]
    """
    prompts = []
    for md_file in PROMPTS_DIR.rglob("*.md"):
        if md_file.name == "README.md":
            continue
        # 转换为相对路径，去掉 .md 后缀
        rel_path = md_file.relative_to(PROMPTS_DIR)
        prompt_path = str(rel_path.with_suffix("")).replace("\\", "/")
        prompts.append(prompt_path)
    return sorted(prompts)


def reload_cache():
    """清空提示词缓存（用于开发模式热重载）"""
    _load_prompt_file.cache_clear()


__all__ = ["get_prompt", "list_prompts", "reload_cache"]
