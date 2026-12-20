"""淘宝搜索采集（需登录态）。

淘宝搜索完全依赖登录 Cookie + 动态签名，未登录会直接跳到登录页，
因此本适配器把「取数」和「解析」分开，解析逻辑用 g_page_config 的
JSON 结构，页面结构改动时只需调整 _parse 一处。

配置：export PRICERADAR_TAOBAO_COOKIE="cookie2=...; _m_h5_tk=...;"
"""

from __future__ import annotations

import json
import re

from .base import BaseAdapter, FetchError, FetchQuery, clean_text
from ..models import Product


def _extract_config(page: str) -> dict:
    """g_page_config = {...}; —— 用括号配平截取，避免正则截断嵌套 JSON。"""
    key = page.find("g_page_config")
    if key < 0:
        return {}
    start = page.find("{", key)
    if start < 0:
        return {}
    depth, in_string, escaped = 0, False, False
    for idx in range(start, len(page)):
        char = page[idx]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(page[start : idx + 1])
                except json.JSONDecodeError:
                    return {}
    return {}


def _parse_auctions(config: dict) -> list[dict]:
    try:
        return config["mods"]["itemlist"]["data"]["auctions"]
    except (KeyError, TypeError):
        return []


class TaobaoAdapter(BaseAdapter):
    platform = "tb"
    label = "淘宝"
    requires_cookie = True
    cookie_env = "PRICERADAR_TAOBAO_COOKIE"
    SEARCH_URL = "https://s.taobao.com/search"

    def search(self, query: FetchQuery) -> list[Product]:
        if not self.cookie:
            raise FetchError("淘宝搜索需要登录 Cookie：export PRICERADAR_TAOBAO_COOKIE='...'")
        page = self.fetch(self.SEARCH_URL, params={"q": query.keyword, "s": 0})
        if "login.taobao.com" in page or "亲，请登录" in page:
            raise FetchError("淘宝登录态已失效，请重新导出 Cookie。")

        config = _extract_config(page)
        auctions = _parse_auctions(config)
        if not auctions:
            # 兜底：部分灰度页面直接内联 JSON 数组
            raw = re.findall(r'"raw_title":"(.*?)".*?"view_price":"([\d.]+)"', page)
            auctions = [{"raw_title": t, "view_price": p} for t, p in raw]
        if not auctions:
            raise FetchError("淘宝未解析到商品：可能是风控页或页面结构变更。")

        products: list[Product] = []
        for item in auctions[: query.limit]:
            title = clean_text(item.get("raw_title", ""))
            try:
                price = float(str(item.get("view_price", "0")).replace(",", ""))
            except ValueError:
                continue
            if not title or price <= 0:
                continue
            item_id = str(item.get("nid") or item.get("item_id") or abs(hash(title)) % 10**11)
            sales_text = str(item.get("view_sales", "0"))
            sales = int(re.sub(r"[^\d]", "", sales_text) or 0)
            if "万" in sales_text:
                sales *= 10000
            products.append(
                Product(
                    platform="tb",
                    item_id=item_id,
                    title=title,
                    price=price,
                    list_price=price,
                    sales=sales,
                    shop=clean_text(item.get("nick", "淘宝店铺")),
                    shop_rating=0.0,
                    url="https:" + item.get("detail_url", "") if item.get("detail_url") else
                    f"https://item.taobao.com/item.htm?id={item_id}",
                )
            )
        return products
