import json
import threading
import time
from datetime import datetime
from typing import Any, Dict, Optional

import httpx

from videocaptioner.config import LOG_PATH
from videocaptioner.core.llm.context import get_task_context

LLM_LOG_FILE = LOG_PATH / "llm_requests.jsonl"
MAX_LOG_SIZE = 10 * 1024 * 1024  # 10MB

# 未配对的请求条目最长保留时间。请求失败/重试失败时不会走到
# log_llm_response()，条目若无人清理会永久驻留（翻译并发最高 50 线程，
# 每条都带着完整 prompt，长期使用会持续吃内存）。
PENDING_TTL_SECONDS = 300

_log_lock = threading.Lock()
_pending_requests: Dict[int, Dict[str, Any]] = {}  # 暂存请求信息，等待响应后合并
# 线程本地队列：httpx 的事件钩子与调用方在同一线程执行，因此按线程配对
# 才能保证"请求体 ↔ 响应体"不串行错配（旧的全局取"第一个已完成"在并发下
# 会把 A 的请求配上 B 的响应）。
_tls = threading.local()


def _tls_pending() -> list:
    q = getattr(_tls, "pending", None)
    if q is None:
        q = []
        _tls.pending = q
    return q


def _drop_stale(entries) -> None:
    """丢弃超时未配对的条目，防止内存无界增长。"""
    now = time.time()
    if isinstance(entries, dict):
        for key in [
            k
            for k, v in entries.items()
            if now - v.get("start_time", now) > PENDING_TTL_SECONDS
        ]:
            entries.pop(key, None)
    else:
        entries[:] = [
            e for e in entries if now - e.get("start_time", now) <= PENDING_TTL_SECONDS
        ]


# ==================== 日志写入 ====================


def _rotate_if_needed() -> None:
    """日志文件过大时轮转"""
    if not LLM_LOG_FILE.exists():
        return
    if LLM_LOG_FILE.stat().st_size < MAX_LOG_SIZE:
        return

    backup = LLM_LOG_FILE.with_suffix(".jsonl.old")
    if backup.exists():
        backup.unlink()
    LLM_LOG_FILE.rename(backup)


def _write_log(entry: Dict[str, Any]) -> None:
    """写入日志"""
    try:
        LOG_PATH.mkdir(parents=True, exist_ok=True)
        with _log_lock:
            _rotate_if_needed()
            with open(LLM_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ==================== HTTPX Hooks ====================


def _on_request(request: httpx.Request) -> None:
    """请求发送前: 暂存请求信息"""
    if "/chat/completions" not in str(request.url):
        return

    try:
        request_body = json.loads(request.content.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        request_body = {"raw": request.content.decode("utf-8", errors="replace")}

    entry = {
        "start_time": time.time(),
        "url": str(request.url),
        "request": request_body,
    }
    _tls_pending().append(entry)
    with _log_lock:
        _drop_stale(_pending_requests)
        _pending_requests[id(request)] = entry
    _drop_stale(_tls_pending())


def _on_response(response: httpx.Response) -> None:
    """响应接收后: 记录状态码和耗时"""
    request = response.request
    pending = _pending_requests.get(id(request))
    if pending is None:
        # 回退到本线程最近一条（钩子线程与请求线程一致时）
        q = _tls_pending()
        pending = q[-1] if q else None
    if not pending:
        return

    pending["status"] = response.status_code
    pending["duration_ms"] = int((time.time() - pending["start_time"]) * 1000)
    pending["completed"] = True  # 标记响应已完成


# ==================== 公开 API ====================


def _proxy_config() -> tuple:
    """读取代理开关与手动代理地址。

    返回 (开关是否开启, 手动代理地址或 None)。
    导入失败时按 (False, None) 处理（全部直连）。
    """
    try:
        from videocaptioner.ui.common.config import cfg

        enabled = bool(cfg.get(cfg.llm_proxy_enabled))
        raw = str(cfg.get(cfg.llm_proxy_url) or "").strip()
        return enabled, (_normalize_proxy_url(raw) if raw else None)
    except Exception:
        return False, None


def _proxy_signature() -> tuple:
    """代理配置指纹：(开关, 手动地址)。任一变化客户端都需重建。"""
    return _proxy_config()


def _normalize_proxy_url(raw: str) -> Optional[str]:
    """规整手动填写的代理地址。

    兼容 "127.0.0.1:7890" / "http://127.0.0.1:7890" / "socks5://..." 等写法。
    """
    raw = (raw or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "http://" + raw
    return raw


def _detect_system_proxy() -> Optional[str]:
    """自动检测本机代理地址。

    顺序：用户手动填写的代理地址 → 环境变量（HTTPS_PROXY 等）→
    Windows 系统代理（注册表，Clash / V2Ray / 系统设置里开的代理
    都写在这里）。检测不到返回 None（httpx 的 trust_env 不会读
    注册表，所以注册表这一步是"自动检测本机代理"的关键）。
    """
    _, manual = _proxy_config()
    if manual:
        return manual

    import os

    for var in (
        "HTTPS_PROXY",
        "https_proxy",
        "HTTP_PROXY",
        "http_proxy",
        "ALL_PROXY",
        "all_proxy",
    ):
        value = os.environ.get(var, "").strip()
        if value:
            return value

    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        )
        try:
            enabled = winreg.QueryValueEx(key, "ProxyEnable")[0]
            server = (winreg.QueryValueEx(key, "ProxyServer")[0] or "").strip()
        finally:
            winreg.CloseKey(key)

        if not enabled or not server:
            return None

        # ProxyServer 可能是 "127.0.0.1:7890"，也可能是
        # "http=...;https=...;ftp=..." 的分协议写法
        if "=" in server:
            mapping = {}
            for part in server.split(";"):
                if "=" in part:
                    scheme, addr = part.split("=", 1)
                    mapping[scheme.strip().lower()] = addr.strip()
            server = mapping.get("https") or mapping.get("http") or ""

        if server and "://" not in server:
            server = "http://" + server
        return server or None
    except Exception:
        return None


# 回环地址直连 mount：无论开关状态如何，本机模型（Ollama / LM Studio）
# 的请求永远不进代理 —— 本机通信没有理由绕一圈。
# 注意：每个 httpx.HTTPTransport() 构造都会创建 SSL 上下文并加载整份 CA
# 证书（约 0.28s×3），不能在模块级创建，否则启动导入被拖慢 ~0.85s。
_LOOPBACK_MOUNTS: Optional[Dict[str, httpx.HTTPTransport]] = None


class _SharedLoopbackTransport(httpx.HTTPTransport):
    """进程级共享的回环直连 transport：拦截 close()。

    openai 客户端被 GC 时会触发 __del__ → close() → httpx.Client.close()，
    把 mounts 里的所有 transport 一并关闭 —— 共享实例被关会杀掉在途的
    本地模型请求。close 置空后连接池由进程退出统一回收，单个客户端
    的生死不再影响共享 transport。
    """

    def close(self) -> None:
        pass


def _get_loopback_mounts() -> Dict[str, httpx.HTTPTransport]:
    """回环直连 mounts（延迟创建 + 进程内复用）"""
    global _LOOPBACK_MOUNTS
    if _LOOPBACK_MOUNTS is None:
        _LOOPBACK_MOUNTS = {
            "all://localhost": _SharedLoopbackTransport(),
            "all://127.0.0.1": _SharedLoopbackTransport(),
            "all://[::1]": _SharedLoopbackTransport(),
        }
    return _LOOPBACK_MOUNTS


def create_httpx_client(**kwargs: Any) -> httpx.Client:
    """统一的 httpx 客户端，按"代理开关"决定外网请求的走向：

    - **开关关闭（默认）**：全部直连（trust_env=False），不读任何代理，
      适合国内可直连的接口（DeepSeek / 硅基流动 / NVIDIA NIM / 本地模型等）。
    - **开关开启**：自动检测本机代理（环境变量 + Windows 系统代理），
      外网请求走检测到的代理；同时回环地址仍然强制直连，避免本地
      模型被送进代理绕一圈导致连接变慢甚至失败。

    实现说明：httpx 的 mounts 按 pattern 特异性排序，"all://localhost"
    等回环条目比兜底的 "all://" 更具体，因此优先生效。
    """
    mounts = dict(kwargs.pop("mounts", None) or {})
    mounts.update(_get_loopback_mounts())

    proxy_on, _ = _proxy_config()
    if proxy_on:
        proxy = _detect_system_proxy()
        if proxy:
            if proxy.startswith(("socks4", "socks5")):
                # socks 代理需要额外依赖，缺库时给出明确提示而不是神秘报错
                try:
                    import socksio  # noqa: F401
                except ImportError:
                    raise RuntimeError(
                        "使用 SOCKS 代理需要 socksio 库：请在运行环境中执行 "
                        "pip install socksio 后重试，或改用 http:// 代理地址"
                    ) from None
            mounts["all://"] = httpx.HTTPTransport(proxy=proxy)
        else:
            # 没检出代理时交给环境变量机制兜底（trust_env 默认为 True）
            kwargs.setdefault("trust_env", True)
    else:
        # 关闭开关 = 不读环境变量代理，全部直连
        kwargs.setdefault("trust_env", False)

    kwargs["mounts"] = mounts
    # 与 openai SDK 默认客户端保持一致的行为
    kwargs.setdefault("follow_redirects", True)
    # openai SDK 的 DEFAULT_TIMEOUT 是 Timeout(600, connect=5)；
    # 显式收紧到 300s：坏连接/免费服务排队不应让单次请求挂太久
    # （配合 SDK max_retries=1，单次调用最坏 2×300s=10 分钟见分晓，
    # 之前 600s×3 次要等 30 分钟，表现为进度条长时间不动）。
    kwargs.setdefault("timeout", httpx.Timeout(300.0, connect=5.0))
    kwargs.setdefault(
        "limits", httpx.Limits(max_connections=1000, max_keepalive_connections=100)
    )
    return httpx.Client(**kwargs)


def create_logging_http_client() -> httpx.Client:
    """创建带日志记录的 HTTPX 客户端（回环地址绕过系统代理）"""
    return create_httpx_client(
        event_hooks={
            "request": [_on_request],
            "response": [_on_response],
        }
    )


def log_llm_response(response: Any) -> None:
    """记录完整的请求+响应（在 SDK 解析响应后调用）"""
    pending = None

    # 1) 优先取本线程最近一条待配对记录 —— 并发下保证请求/响应不错配
    q = _tls_pending()
    for entry in reversed(q):
        if entry.get("completed"):
            pending = entry
            break
    if pending is None and q:
        pending = q[-1]

    if pending is not None:
        try:
            q.remove(pending)
        except ValueError:
            pass
        # 同步从全局表中摘除同一对象
        with _log_lock:
            for key, value in list(_pending_requests.items()):
                if value is pending:
                    del _pending_requests[key]
                    break
    else:
        # 2) 回退：钩子若在别的线程执行，沿用旧的全局匹配
        if not _pending_requests:
            return
        completed_key = None
        for key, item in _pending_requests.items():
            if item.get("completed"):
                completed_key = key
                break
        key = completed_key if completed_key is not None else next(
            iter(_pending_requests)
        )
        pending = _pending_requests.pop(key)

    # 序列化完整响应体
    response_data = {}
    if response and hasattr(response, "model_dump"):
        response_data = response.model_dump()

    # 获取任务上下文
    ctx = get_task_context()

    log_entry = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "task_id": ctx.task_id if ctx else "",
        "file_name": ctx.file_name if ctx else "",
        "stage": ctx.stage if ctx else "",
        "url": pending.get("url", ""),
        "status": pending.get("status", 0),
        "duration_ms": pending.get("duration_ms", 0),
        "request": pending.get("request", {}),
        "response": response_data,
    }

    _write_log(log_entry)
