"""采集层公共设施：限速、重试、UA 轮换、Cookie 注入。

真实平台的反爬策略各不相同，但「礼貌抓取」的骨架是共用的：
  - 请求间隔限速（默认 ~1 次/秒，可按平台调整）
  - 指数退避重试（仅对网络错误 / 5xx 重试，4xx 直接失败，避免无意义放大）
  - 随机 UA，避免单一指纹被秒封
  - Cookie 由环境变量注入，不落盘、不写死
"""

from __future__ import annotations

import gzip
import random
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1",
]


class FetchError(RuntimeError):
    """采集失败（网络、风控、解析不到数据等）。"""


@dataclass
class FetchQuery:
    keyword: str
    limit: int = 20
    min_price: float = 0.0
    max_price: float = 0.0


class RateLimiter:
    def __init__(self, interval: float = 1.0) -> None:
        self.interval = max(interval, 0.0)
        self._last = 0.0

    def wait(self) -> None:
        delta = time.monotonic() - self._last
        if delta < self.interval:
            time.sleep(self.interval - delta)
        self._last = time.monotonic()


class BaseAdapter:
    platform = ""
    label = ""
    requires_cookie = True
    #: Cookie 从哪个环境变量读取
    cookie_env = ""

    def __init__(
        self,
        timeout: float = 8.0,
        retries: int = 2,
        qps: float = 1.0,
        cookie: str | None = None,
        verbose: bool = False,
    ) -> None:
        self.timeout = timeout
        self.retries = retries
        self.limiter = RateLimiter(1.0 / qps if qps > 0 else 1.0)
        self.cookie = cookie
        self.verbose = verbose

    # ---------- 子类必须实现 ----------
    def search(self, query: FetchQuery) -> list:  # -> list[Product]
        raise NotImplementedError

    # ---------- 公共 HTTP ----------
    def _headers(self, extra: dict | None = None) -> dict:
        headers = {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "close",
        }
        if self.cookie:
            headers["Cookie"] = self.cookie
        if extra:
            headers.update(extra)
        return headers

    def fetch(self, url: str, params: dict | None = None, extra_headers: dict | None = None) -> str:
        if params:
            url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params)}"
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            self.limiter.wait()
            req = urllib.request.Request(url, headers=self._headers(extra_headers))
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read()
                    encoding = resp.headers.get("Content-Encoding", "")
                    if encoding == "gzip":
                        raw = gzip.decompress(raw)
                    elif encoding == "deflate":
                        raw = zlib.decompress(raw, -zlib.MAX_WBITS)
                    charset = resp.headers.get_content_charset() or "utf-8"
                    if charset.lower() in ("gbk", "gb2312", "gb18030"):
                        charset = "gb18030"
                    return raw.decode(charset, errors="replace")
            except urllib.error.HTTPError as exc:
                if exc.code in (403, 429):
                    raise FetchError(
                        f"{self.label} 触发风控（HTTP {exc.code}）。请更新 Cookie / 降低频率后重试。"
                    ) from exc
                if exc.code < 500:
                    raise FetchError(f"{self.label} 请求失败：HTTP {exc.code}") from exc
                last_error = exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
            if attempt < self.retries:
                time.sleep(0.8 * (2**attempt))
        raise FetchError(f"{self.label} 网络异常，已重试 {self.retries} 次：{last_error}")


def clean_text(value: str) -> str:
    """压缩空白并去掉零宽字符，适配各平台返回的脏 HTML 文本。"""
    text = (value or "").replace("\u200b", "").replace("\xa0", " ")
    return " ".join(text.split()).strip()
