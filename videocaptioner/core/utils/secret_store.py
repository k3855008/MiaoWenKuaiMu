"""API Key 加密存储（Windows DPAPI，零新依赖）。

Windows 下用 `crypt32.dll` 的 `CryptProtectData`/`CryptUnprotectData` 对
密钥做当前用户范围的加密，密文以 ``dpapi::<base64>`` 前缀落盘。非
Windows 平台无 DPAPI，退回明文直存并告警（本应用以 Windows 打包为主）。

- 空值原样透传（不加密）。
- 旧明文值首次读取时透明透传，下次保存自动迁移为密文，无需迁移脚本。
- 解密失败（如换了 Windows 用户）降级返回原值并记日志，不崩溃。
"""

import base64
import ctypes
import sys
from ctypes import wintypes

from videocaptioner.core.utils.logger import setup_logger

logger = setup_logger("secret_store")

_PREFIX = "dpapi::"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _is_windows() -> bool:
    return sys.platform == "win32"


def _to_blob(data: bytes) -> _DATA_BLOB:
    """把字节串包成 DATA_BLOB（精确长度，无末尾多余的 NUL 字节）。"""
    buf = (ctypes.c_char * len(data)).from_buffer_copy(data)
    return _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))


def _blob_to_bytes(blob: _DATA_BLOB) -> bytes:
    return ctypes.string_at(blob.pbData, blob.cbData)


def _local_free(ptr) -> None:
    if ptr:
        ctypes.windll.kernel32.LocalFree(ptr)


def encrypt_secret(plaintext: str) -> str:
    """加密密钥。空值原样返回；加密失败/非 Windows 退回明文。"""
    if not plaintext:
        return ""
    if not _is_windows():
        logger.warning("非 Windows 平台无法使用 DPAPI，API Key 将以明文存储")
        return plaintext

    try:
        # DPAPI 约定输入为 UTF-16LE
        raw = plaintext.encode("utf-16-le")
        in_blob = _to_blob(raw)
        out_blob = _DATA_BLOB()
        crypt32 = ctypes.windll.crypt32
        if not crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        ):
            logger.error("CryptProtectData 调用失败，API Key 将以明文存储")
            return plaintext
        try:
            cipher = _blob_to_bytes(out_blob)
            return _PREFIX + base64.b64encode(cipher).decode("ascii")
        finally:
            _local_free(out_blob.pbData)
    except Exception:
        logger.exception("加密 API Key 失败，将退回明文存储")
        return plaintext


def decrypt_secret(value: str) -> str:
    """解密密文；非 dpapi 前缀的值（明文/旧值）透明透传。"""
    if not value.startswith(_PREFIX):
        return value
    if not _is_windows():
        logger.warning("非 Windows 平台无法解密 DPAPI，返回密文原值")
        return value

    payload = value[len(_PREFIX):]
    try:
        cipher = base64.b64decode(payload.encode("ascii"))
        in_blob = _to_blob(cipher)
        out_blob = _DATA_BLOB()
        crypt32 = ctypes.windll.crypt32
        if not crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            _CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(out_blob),
        ):
            logger.error("CryptUnprotectData 调用失败（可能已更换 Windows 用户），返回原值")
            return value
        try:
            raw = _blob_to_bytes(out_blob)
            return raw.decode("utf-16-le", errors="replace")
        finally:
            _local_free(out_blob.pbData)
    except Exception:
        logger.exception("解密 API Key 失败，返回原值")
        return value
