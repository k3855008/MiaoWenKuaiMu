"""Unified LLM client for the application."""

import os
import threading
from typing import TYPE_CHECKING, Any, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

if TYPE_CHECKING:
    # openai SDK 顶层 import 耗时约 0.6s，运行期延迟加载（见下），
    # 类型标注仅在静态检查时需要
    from openai import OpenAI  # noqa: F401

# openai SDK 延迟导入：其顶层 import 耗时约 0.6s，且位于启动导入链上
# （config→translate→asr→whisper_api→本模块），延迟后主窗口能提前 ~0.6s 显示。
# 首次真正调用 LLM 时才加载，之后由 sys.modules 缓存。
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_random_exponential,
)

from videocaptioner.core.utils.cache import get_llm_cache, memoize
from videocaptioner.core.utils.logger import setup_logger

from .request_logger import (
    _proxy_signature,
    create_httpx_client,
    create_logging_http_client,
    log_llm_response,
)

__all__ = [
    "normalize_base_url",
    "is_local_base_url",
    "get_llm_client",
    "reset_llm_client",
    "configure_llm",
    "create_httpx_client",
]

_global_client: Optional["OpenAI"] = None
# 记录创建当前客户端时所使用的 (base_url, api_key)。用户在设置里切换 LLM
# 服务或改 Key 时，运行期只会更新环境变量；若不复核签名，旧客户端会一直被
# 复用 —— 表现为"改了 Key 还是走旧服务，必须重启软件"。
_client_signature: Optional[Tuple[str, str, bool, str]] = None
_client_lock = threading.Lock()

logger = setup_logger("llm_client")


def normalize_base_url(base_url: str) -> str:
    """Normalize API base URL by ensuring /v1 suffix when needed."""
    url = base_url.strip()
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")

    if not path:
        path = "/v1"

    normalized = urlunparse(
        (
            parsed.scheme,
            parsed.netloc,
            path,
            parsed.params,
            parsed.query,
            parsed.fragment,
        )
    )

    return normalized


# 本机地址（本地模型服务）的主机名白名单
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "[::1]"}


def is_local_base_url(base_url: str) -> bool:
    """判断 base_url 是否指向本机（Ollama / LM Studio 等本地服务）。

    兼容不带 scheme 的写法（如 "localhost:11434/v1"）。
    """
    raw = (base_url or "").strip()
    if not raw:
        return False
    candidate = raw if "://" in raw else f"//{raw}"
    try:
        host = (urlparse(candidate).hostname or "").lower()
    except Exception:
        return False
    if not host:
        return False
    return host in _LOCAL_HOSTS or host.endswith(".localhost")


def _env_signature() -> Tuple[str, str, bool, str]:
    """当前环境变量所代表的 LLM 配置指纹（含代理开关与手动代理地址）。

    代理配置也纳入签名：用户切换开关或改手动代理地址后，缓存的
    客户端必须重建，否则旧客户端仍按旧的网络走向发请求（改了
    开关像没改一样）。
    """
    raw_base = os.getenv("OPENAI_BASE_URL", "").strip()
    base_url = normalize_base_url(raw_base) if raw_base else ""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    proxy_enabled, proxy_url = _proxy_signature()
    return base_url, api_key, proxy_enabled, proxy_url or ""


def reset_llm_client() -> None:
    """丢弃缓存的客户端，下次取用时按当前环境变量重建。"""
    global _global_client, _client_signature
    with _client_lock:
        _global_client = None
        _client_signature = None


def configure_llm(base_url: str, api_key: str) -> None:
    """写入 LLM 环境变量并显式失效旧客户端。

    集中收口凭据设置：调用方若直接写 os.environ 而漏掉 reset_llm_client，
    切换服务/改 Key 后旧客户端仍会被复用（表现为"改了 Key 还是走旧服务"）。
    """
    os.environ["OPENAI_BASE_URL"] = base_url
    os.environ["OPENAI_API_KEY"] = api_key
    reset_llm_client()


def get_llm_client() -> "OpenAI":
    """Get LLM client instance (thread-safe).

    配置（base_url / api_key）变化时自动重建，无需重启程序。
    """
    from openai import OpenAI  # 延迟导入（启动提速），见文件头注释

    global _global_client, _client_signature

    signature = _env_signature()
    if _global_client is not None and _client_signature == signature:
        return _global_client

    with _client_lock:
        if _global_client is not None and _client_signature == signature:
            return _global_client

        base_url, api_key = signature[0], signature[1]

        if not base_url or not api_key:
            raise ValueError(
                "OPENAI_BASE_URL and OPENAI_API_KEY environment variables must be set"
            )

        # 旧客户端不显式 close：此时可能有其它线程正在用它发请求，
        # 强行关闭会打断在途请求；交给 GC 回收即可（重建只在切配置时发生）。
        _global_client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            # SDK 默认 2 次重试；配合 httpx 300s 超时，最坏 2×300s 就报错，
            # 避免坏连接上进度条"卡死"半小时。失败批次由上层自动重试一轮。
            max_retries=1,
            http_client=create_logging_http_client(),
        )
        _client_signature = signature

    return _global_client


def before_sleep_log(retry_state: RetryCallState) -> None:
    logger.warning(
        "Rate Limit Error, sleeping and retrying... Please lower your thread concurrency or use better OpenAI API."
    )


def _is_rate_limit_error(exception: BaseException) -> bool:
    """tenacity 重试谓词：openai.RateLimitError 判定（openai 延迟导入）。

    注意: 新版 tenacity 的 retry_if_exception 谓词约定是**接收异常
    对象**(retry.py: self.predicate(exception)), 不是旧版的
    RetryCallState —— 收错参数会把真实错误顶替成 AttributeError
    ('ValueError' object has no attribute 'outcome')。
    """
    import openai

    return isinstance(exception, openai.RateLimitError)


@retry(
    stop=stop_after_attempt(10),
    wait=wait_random_exponential(multiplier=1, min=5, max=60),
    retry=retry_if_exception(_is_rate_limit_error),
    before_sleep=before_sleep_log,
)
def _call_llm_api(
    messages: List[dict],
    model: str,
    temperature: float = 1,
    **kwargs: Any,
) -> Any:
    """实际调用 LLM API（带重试）"""
    client = get_llm_client()

    response = client.chat.completions.create(
        model=model,
        messages=messages,  # pyright: ignore[reportArgumentType]
        temperature=temperature,
        **kwargs,
    )

    # 记录响应内容
    log_llm_response(response)

    return response


@memoize(get_llm_cache(), expire=3600, typed=True)
def call_llm(
    messages: List[dict],
    model: str,
    temperature: float = 1,
    **kwargs: Any,
) -> Any:
    """Call LLM API with automatic caching."""
    response = _call_llm_api(messages, model, temperature, **kwargs)

    if not (
        response
        and hasattr(response, "choices")
        and response.choices
        and len(response.choices) > 0
        and hasattr(response.choices[0], "message")
        and response.choices[0].message.content
    ):
        raise ValueError("Invalid OpenAI API response: empty choices or content")

    return response
