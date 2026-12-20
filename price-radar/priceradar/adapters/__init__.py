"""适配器注册表：source -> 适配器实例。

采集层对上层暴露的契约只有一个方法：
    adapter.search(FetchQuery) -> list[Product]
新增平台时只需在这里注册，清洗 / 分析 / 可视化无需改动。
"""

from __future__ import annotations

import os

from .base import BaseAdapter, FetchError, FetchQuery
from .demo import DemoAdapter
from .jd import JDAdapter
from .pdd import PDDAdapter
from .taobao import TaobaoAdapter

LIVE_ADAPTERS = {"jd": JDAdapter, "tb": TaobaoAdapter, "pdd": PDDAdapter}
SOURCE_LABEL = {
    "demo": "演示源 · 离线确定性数据",
    "live": "真实平台 · 需登录 Cookie",
}


def build_adapters(
    source: str = "demo",
    platforms: tuple[str, ...] = ("jd", "tb", "pdd"),
    **options,
) -> list[BaseAdapter]:
    if source == "demo":
        return [DemoAdapter(platforms=platforms, **options)]

    adapters: list[BaseAdapter] = []
    for key in platforms:
        cls = LIVE_ADAPTERS.get(key)
        if not cls:
            continue
        cookie = os.environ.get(cls.cookie_env) or None
        adapters.append(cls(cookie=cookie, **options))
    if not adapters:
        raise FetchError(f"未知平台组合：{platforms}")
    return adapters


__all__ = [
    "BaseAdapter",
    "FetchError",
    "FetchQuery",
    "DemoAdapter",
    "JDAdapter",
    "TaobaoAdapter",
    "PDDAdapter",
    "LIVE_ADAPTERS",
    "SOURCE_LABEL",
    "build_adapters",
]
