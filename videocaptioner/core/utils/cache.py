"""Disk cache utility for API responses and computation results.

This module provides a simple interface for caching using diskcache.
Can be used by translation, ASR, and other modules that need caching.
"""

import functools
import hashlib
import json
import threading
from dataclasses import asdict, is_dataclass
from typing import Any

from diskcache import Cache

from videocaptioner.config import CACHE_PATH

# Global cache switch
_cache_enabled = True

# 线程级缓存旁路：连接测试等场景需要在 memoize 包装下发起真实请求。
# 用 threading.local 保证只影响当前线程（测试线程），不干扰其他任务的缓存。
_no_cache_local = threading.local()


class cache_bypass:
    """线程内临时禁用缓存（memoize 包装的函数直接执行真实调用）。

    用法:
        with cache_bypass():
            translator._translate_chunk(data)  # 真实请求，不读写缓存
    """

    def __enter__(self):
        self._prev = getattr(_no_cache_local, "bypass", False)
        _no_cache_local.bypass = True
        return self

    def __exit__(self, exc_type, exc, tb):
        _no_cache_local.bypass = self._prev
        return False


def enable_cache() -> None:
    """Enable caching globally."""
    global _cache_enabled
    _cache_enabled = True


def disable_cache() -> None:
    """Disable caching globally."""
    global _cache_enabled
    _cache_enabled = False


def is_cache_enabled() -> bool:
    """Check if caching is enabled."""
    return _cache_enabled


# 懒加载缓存实例：原来在 import 时就创建 5 个 diskcache.Cache，
# 缓存目录不可写（磁盘满/杀软锁定/只读目录）会让整个程序启动即崩。
# 改为首次调用 get_xxx_cache() 时创建；创建失败降级为进程内内存缓存。

_MemoryCacheShim = None  # type: type


def _make_memory_shim():
    """diskcache 不可用时的进程内内存降级实现（仅实现用到的 API）"""

    class _MemoryCache:
        def __init__(self):
            self._store = {}
            self._lock = threading.Lock()

        def get(self, key, default=None):
            with self._lock:
                return self._store.get(key, default)

        def set(self, key, value, expire=None):
            with self._lock:
                self._store[key] = value

        def delete(self, key):
            with self._lock:
                self._store.pop(key, None)

        def clear(self):
            with self._lock:
                n = len(self._store)
                self._store.clear()
            return n

        def __len__(self):
            with self._lock:
                return len(self._store)

        def memoize(self, **kwargs):
            def decorator(func):
                @functools.wraps(func)
                def wrapper(*args, **kw):
                    return func(*args, **kw)  # 内存降级不做持久缓存
                return wrapper
            return decorator

    return _MemoryCache


@functools.lru_cache(maxsize=None)
def _get_cache(name: str, **kwargs):
    """按名称懒加载缓存实例，失败时降级为内存缓存"""
    try:
        return Cache(str(CACHE_PATH / name), **kwargs)
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(
            f"磁盘缓存初始化失败({name})，降级为内存缓存: {e}"
        )
        global _MemoryCacheShim
        if _MemoryCacheShim is None:
            _MemoryCacheShim = _make_memory_shim()
        return _MemoryCacheShim()


def get_llm_cache() -> Cache:
    """Get LLM translation cache instance."""
    return _get_cache("llm_translation")


def get_asr_cache() -> Cache:
    """Get ASR results cache instance."""
    return _get_cache("asr_results", tag_index=True)


def get_translate_cache() -> Cache:
    """Get translate cache instance."""
    return _get_cache("translate_results")


def get_tts_cache() -> Cache:
    """Get TTS audio cache instance."""
    return _get_cache("tts_audio")


def get_version_state_cache() -> Cache:
    """Get version check state cache instance."""
    return _get_cache("version_state")


def clear_all_caches() -> int:
    """清空ASR、翻译、LLM、TTS等结果缓存。

    不清理版本检查状态和模型下载临时文件。

    Returns:
        被清理的缓存条目总数
    """
    total = 0
    for get in (get_llm_cache, get_translate_cache, get_asr_cache, get_tts_cache):
        try:
            cache_instance = get()
            total += len(cache_instance)
            cache_instance.clear()
        except Exception:
            continue
    return total


def memoize(cache_instance: Cache, **kwargs):
    """Decorator to cache function results with global switch support.

    This is a thin wrapper around diskcache.Cache.memoize() that respects
    the global cache enable/disable setting.

    Args:
        cache_instance: Cache instance to use (from get_llm_cache(), etc.)
        **kwargs: Arguments passed to cache.memoize() (expire, typed, etc.)

    Returns:
        Decorated function

    Examples:
        @memoize(get_llm_cache(), expire=3600, typed=True)
        def call_api(prompt: str):
            response = client.chat.completions.create(...)
            if not response.choices:
                raise ValueError("Invalid response")  # Exceptions are not cached
            return response
    """

    def decorator(func):
        memoized_func = cache_instance.memoize(**kwargs)(func)

        @functools.wraps(func)
        def wrapper(*args, **kw):
            if _cache_enabled and not getattr(_no_cache_local, "bypass", False):
                return memoized_func(*args, **kw)
            return func(*args, **kw)

        return wrapper

    return decorator


def generate_cache_key(data: Any) -> str:
    """Generate cache key from data (supports dataclasses, dicts, lists).

    Args:
        data: Data to generate key from

    Returns:
        SHA256 hash of the data
    """

    def _serialize(obj: Any) -> Any:
        """Recursively serialize object to JSON-serializable format"""
        if is_dataclass(obj) and not isinstance(obj, type):
            return asdict(obj)  # type: ignore
        elif isinstance(obj, list):
            return [_serialize(item) for item in obj]
        elif isinstance(obj, dict):
            return {k: _serialize(v) for k, v in obj.items()}
        else:
            return obj

    serialized_data = _serialize(data)
    data_str = json.dumps(serialized_data, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(data_str.encode()).hexdigest()
