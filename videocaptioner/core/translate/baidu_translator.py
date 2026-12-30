"""百度翻译器(百度翻译开放平台通用翻译 API)"""

import hashlib
import random
import threading
import time
from typing import Callable, List, Optional

import requests

from videocaptioner.core.entities import SubtitleProcessData
from videocaptioner.core.translate.base import CONNECT_TIMEOUT, BaseTranslator, logger
from videocaptioner.core.translate.types import BAIDU_LANG_MAP, TargetLanguage
from videocaptioner.core.utils.cache import generate_cache_key


class BaiduTranslator(BaseTranslator):
    """百度翻译器

    百度翻译开放平台: https://fanyi-api.baidu.com (国内直连无需代理)
    免费额度: 普通版 5 万字符/月(QPS=1), 个人实名认证升级高级版后
    100 万字符/月(QPS=10)。

    批量方式: 多条字幕用换行拼接成多行 q 一次提交, 百度按行返回
    trans_result 数组; 行数与发送不匹配时整组放弃(避免译文错位)。
    QPS 有限(普通版 1 / 高级版 10), 客户端限速 + 54003 退避重试。
    """

    ENDPOINT = "https://fanyi-api.baidu.com/api/trans/vip/translate"
    # q 上限 6000 字节(UTF-8), 留余量
    MAX_Q_BYTES = 5500
    # 初始请求间隔(秒): 高级版 QPS=10; 标准版 QPS=1, 撞到 54003
    # 后自适应放慢到 1.1s(见 _request), 本次会话内保持
    MIN_REQUEST_INTERVAL = 0.15
    # 标准版 QPS=1 对应的请求间隔
    STANDARD_QPS_INTERVAL = 1.1

    def __init__(
        self,
        thread_num: int,
        batch_num: int,
        target_language: TargetLanguage,
        update_callback: Optional[Callable],
        app_id: str = "",
        secret_key: str = "",
    ):
        super().__init__(
            thread_num=thread_num,
            batch_num=batch_num,
            target_language=target_language,
            update_callback=update_callback,
        )
        self.timeout = 20
        self.session = requests.Session()
        self.app_id = (app_id or "").strip()
        self.secret_key = (secret_key or "").strip()
        self.min_request_interval = self.MIN_REQUEST_INTERVAL
        self._last_request_ts = 0.0
        self._rate_lock = threading.Lock()

    def _sign(self, q: str, salt: str) -> str:
        """百度签名规则: MD5(appid + q + salt + 密钥)"""
        raw = self.app_id + q + salt + self.secret_key
        return hashlib.md5(raw.encode("utf-8")).hexdigest()

    def _throttle(self):
        """客户端限速, 保护免费 QPS 配额"""
        with self._rate_lock:
            wait = self.min_request_interval - (time.time() - self._last_request_ts)
            if wait > 0:
                time.sleep(wait)
            self._last_request_ts = time.time()

    def _request(self, q: str, target: str, retries: int = 2) -> List[str]:
        """单次请求, 54003(QPS 超限)退避重试"""
        for attempt in range(retries + 1):
            self._throttle()
            salt = str(random.randint(32768, 2**31))
            response = self.session.post(
                self.ENDPOINT,
                data={
                    "q": q,
                    "from": "auto",
                    "to": target,
                    "appid": self.app_id,
                    "salt": salt,
                    "sign": self._sign(q, salt),
                },
                timeout=(CONNECT_TIMEOUT, self.timeout),
            )
            response.raise_for_status()
            payload = response.json()
            error_code = str(payload.get("error_code", "") or "")
            if not error_code:
                return [
                    item.get("dst", "")
                    for item in payload.get("trans_result", [])
                ]
            if error_code == "54003" and attempt < retries:
                # 标准版 QPS=1: 撞到限流说明当前账号配额就是 1,
                # 自适应放慢并保持, 避免后续请求继续撞墙浪费时间
                self.min_request_interval = max(
                    self.min_request_interval, self.STANDARD_QPS_INTERVAL
                )
                time.sleep(1.5)
                continue
            raise RuntimeError(
                f"百度翻译错误 {error_code}: {payload.get('error_msg', '')}"
            )
        return []

    def _translate_chunk(
        self, subtitle_chunk: List[SubtitleProcessData]
    ) -> List[SubtitleProcessData]:
        """翻译字幕块(多行合并请求)"""
        target = BAIDU_LANG_MAP.get(self.target_language)
        if not target:
            logger.error(
                f"百度翻译不支持目标语言: {self.target_language.value}, 请改用其他翻译服务"
            )
            return subtitle_chunk

        # 字幕文本自带换行(srt/vtt 多行字幕)时, 百度按行返回, 行数会多于
        # 条数导致整组错位放弃。先把每条字幕拆成行, 逐行组包, 返回后按
        # 条目重新拼回, 行数对齐问题随之消除
        flat: List[tuple] = []  # (data, line)
        expected: dict = {}  # id(data) -> (data, 期望行数)
        for data in subtitle_chunk:
            text = data.original_text[:5000]
            lines = text.split("\n") if "\n" in text else [text]
            expected[id(data)] = (data, len(lines))
            for line in lines:
                flat.append((data, line))

        # 按字节预算分组, 每组一次请求(含换行分隔符)
        groups: List[List[tuple]] = []
        cur: List[tuple] = []
        cur_bytes = 0
        for item in flat:
            line = item[1]
            size = len(line.encode("utf-8")) + 1
            # 单行超预算: 按字节硬截断(保 UTF-8 边界), 避免 q 超百度
            # 6000 字节上限导致整条报错
            if size > self.MAX_Q_BYTES:
                line = line.encode("utf-8")[: self.MAX_Q_BYTES - 1].decode(
                    "utf-8", "ignore"
                )
                size = len(line.encode("utf-8")) + 1
                item = (item[0], line)
            if cur and cur_bytes + size > self.MAX_Q_BYTES:
                groups.append(cur)
                cur, cur_bytes = [], 0
            cur.append(item)
            cur_bytes += size
        if cur:
            groups.append(cur)

        merged: dict = {}  # id(data) -> 译文行列表
        for group in groups:
            q = "\n".join(line for _, line in group)
            try:
                results = self._request(q, target)
                if len(results) == len(group):
                    for (data, _), dst in zip(group, results):
                        merged.setdefault(id(data), []).append(dst)
                else:
                    # 行数不匹配时整组放弃, 宁缺毋错(译文错位比缺译文更糟)
                    logger.error(
                        f"Baidu translation line mismatch "
                        f"({len(results)}/{len(group)}), group skipped"
                    )
            except Exception as e:
                logger.error(f"Baidu translation failed: {str(e)}")

        # 只写回行数完整的条目: 组请求失败的条目缺行, 不能写残缺译文
        for data, count in expected.values():
            dst_lines = merged.get(id(data))
            if dst_lines and len(dst_lines) == count:
                data.translated_text = "\n".join(dst_lines)

        return subtitle_chunk

    def _get_cache_key(self, chunk: List[SubtitleProcessData]) -> str:
        """生成缓存键"""
        class_name = self.__class__.__name__
        chunk_key = generate_cache_key(chunk)
        lang = self.target_language.value
        return f"{class_name}:{chunk_key}:{lang}"
