"""腾讯翻译器(腾讯云机器翻译 TMT, TC3 签名)"""

import hashlib
import hmac
import json
import threading
import time
from typing import Callable, List, Optional

import requests

from videocaptioner.core.entities import SubtitleProcessData
from videocaptioner.core.translate.base import BaseTranslator, CONNECT_TIMEOUT, logger
from videocaptioner.core.translate.types import TENCENT_LANG_MAP, TargetLanguage
from videocaptioner.core.utils.cache import generate_cache_key


class TencentTranslator(BaseTranslator):
    """腾讯云机器翻译

    腾讯云控制台开通「机器翻译」后获取 SecretId/SecretKey:
    https://console.cloud.tencent.com/cam/capi
    免费额度 500 万字符/月, 国内直连无需代理。

    使用批量接口 TextTranslateBatch(一次最多 25 条), 按序返回
    TargetTextList; 返回条数与发送不匹配时整组放弃(避免译文错位)。
    遇 RequestLimitExceeded 退避重试。
    """

    HOST = "tmt.tencentcloudapi.com"
    ENDPOINT = "https://tmt.tencentcloudapi.com"
    SERVICE = "tmt"
    VERSION = "2018-03-21"
    ACTION = "TextTranslateBatch"
    # 腾讯云公共参数 Region 经 X-TC-Region 请求头传递(不在业务 body 里)
    REGION = "ap-guangzhou"
    # TextTranslateBatch 单次最多 25 条, 单条 ≤2000 字符
    MAX_BATCH_ITEMS = 25
    MAX_TEXT_CHARS = 2000
    # 客户端请求间隔(秒), 批量接口 QPS 有限
    MIN_REQUEST_INTERVAL = 0.3

    def __init__(
        self,
        thread_num: int,
        batch_num: int,
        target_language: TargetLanguage,
        update_callback: Optional[Callable],
        secret_id: str = "",
        secret_key: str = "",
    ):
        super().__init__(
            thread_num=thread_num,
            batch_num=batch_num,
            target_language=target_language,
            update_callback=update_callback,
        )
        self.session = requests.Session()
        self.timeout = 20
        self.secret_id = (secret_id or "").strip()
        self.secret_key = (secret_key or "").strip()
        self._last_request_ts = 0.0
        self._rate_lock = threading.Lock()

    def _throttle(self):
        """客户端限速"""
        with self._rate_lock:
            wait = self.MIN_REQUEST_INTERVAL - (time.time() - self._last_request_ts)
            if wait > 0:
                time.sleep(wait)
            self._last_request_ts = time.time()

    def _tc3_headers(self, payload: str) -> dict:
        """构造 TC3-HMAC-SHA256 签名请求头"""
        timestamp = int(time.time())
        date = time.strftime("%Y-%m-%d", time.gmtime(timestamp))

        canonical_request = "\n".join(
            [
                "POST",
                "/",
                "",
                f"content-type:application/json; charset=utf-8\nhost:{self.HOST}\n"
                f"x-tc-action:{self.ACTION.lower()}\nx-tc-region:{self.REGION}\n",
                "content-type;host;x-tc-action;x-tc-region",
                hashlib.sha256(payload.encode("utf-8")).hexdigest(),
            ]
        )
        string_to_sign = "\n".join(
            [
                "TC3-HMAC-SHA256",
                str(timestamp),
                f"{date}/{self.SERVICE}/tc3_request",
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )
        k_date = hmac.new(
            ("TC3" + self.secret_key).encode("utf-8"),
            date.encode("utf-8"),
            hashlib.sha256,
        ).digest()
        k_service = hmac.new(
            k_date, self.SERVICE.encode("utf-8"), hashlib.sha256
        ).digest()
        k_signing = hmac.new(
            k_service, b"tc3_request", hashlib.sha256
        ).digest()
        signature = hmac.new(
            k_signing, string_to_sign.encode("utf-8"), hashlib.sha256
        ).hexdigest()

        authorization = (
            f"TC3-HMAC-SHA256 Credential={self.secret_id}/{date}/"
            f"{self.SERVICE}/tc3_request, "
            "SignedHeaders=content-type;host;x-tc-action;x-tc-region, "
            f"Signature={signature}"
        )
        return {
            "Authorization": authorization,
            "Content-Type": "application/json; charset=utf-8",
            "Host": self.HOST,
            "X-TC-Action": self.ACTION,
            "X-TC-Version": self.VERSION,
            "X-TC-Region": self.REGION,
            "X-TC-Timestamp": str(timestamp),
        }

    def _build_groups(
        self, subtitle_chunk: List[SubtitleProcessData]
    ) -> List[List[SubtitleProcessData]]:
        """按批量上限分组"""
        return [
            subtitle_chunk[i : i + self.MAX_BATCH_ITEMS]
            for i in range(0, len(subtitle_chunk), self.MAX_BATCH_ITEMS)
        ]

    def _request(
        self, texts: List[str], target: str, retries: int = 2
    ) -> List[str]:
        """单次批量请求, RequestLimitExceeded 退避重试"""
        params = {
            "ProjectId": 0,
            "Source": "auto",
            "Target": target,
            "SourceTextList": texts,
        }
        payload = json.dumps(params, ensure_ascii=False)
        for attempt in range(retries + 1):
            self._throttle()
            response = self.session.post(
                self.ENDPOINT,
                data=payload.encode("utf-8"),
                headers=self._tc3_headers(payload),
                timeout=(CONNECT_TIMEOUT, self.timeout),
            )
            response.raise_for_status()
            body = response.json().get("Response", {})
            error = body.get("Error")
            if not error:
                return body.get("TargetTextList", [])
            code = error.get("Code", "")
            if code in ("RequestLimitExceeded", "LimitExceeded") and attempt < retries:
                time.sleep(1.5)
                continue
            raise RuntimeError(
                f"腾讯翻译错误 {code}: {error.get('Message', '')}"
            )
        return []

    def _translate_chunk(
        self, subtitle_chunk: List[SubtitleProcessData]
    ) -> List[SubtitleProcessData]:
        """翻译字幕块(批量请求)"""
        target = TENCENT_LANG_MAP.get(self.target_language)
        if not target:
            logger.error(
                f"腾讯翻译不支持目标语言: {self.target_language.value}, 请改用其他翻译服务"
            )
            return subtitle_chunk

        for group in self._build_groups(subtitle_chunk):
            texts = [
                data.original_text[: self.MAX_TEXT_CHARS] for data in group
            ]
            try:
                results = self._request(texts, target)
                if len(results) == len(group):
                    for data, dst in zip(group, results):
                        data.translated_text = dst
                else:
                    # 条数不匹配整组放弃, 宁缺毋错(译文错位比缺译文更糟)
                    logger.error(
                        f"Tencent translation count mismatch "
                        f"({len(results)}/{len(group)}), group skipped"
                    )
            except Exception as e:
                logger.error(f"Tencent translation failed: {str(e)}")

        return subtitle_chunk

    def _get_cache_key(self, chunk: List[SubtitleProcessData]) -> str:
        """生成缓存键"""
        class_name = self.__class__.__name__
        chunk_key = generate_cache_key(chunk)
        lang = self.target_language.value
        return f"{class_name}:{chunk_key}:{lang}"
