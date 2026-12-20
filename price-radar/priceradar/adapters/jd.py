"""京东搜索页采集。

真实环境要点：
  - 搜索列表页 https://search.jd.com/Search?keyword=xxx 未登录也可返回部分结果，
    但价格/店铺等字段经常被异步接口替换，必要时配合 item.jd.com 详情页补价；
  - 触发验证码时返回的就是风控页，此时抛 FetchError 由上层降级，不硬刷；
  - 频率务必 ≤1 次/秒，否则 ASM 风控会直接封 IP。

需要登录态时设置环境变量：export PRICERADAR_JD_COOKIE="pt_key=...; pt_pin=..."
"""

from __future__ import annotations

import html
import re

from .base import BaseAdapter, FetchError, FetchQuery, clean_text
from ..models import Product

ITEM_SPLIT = re.compile(r'<li[^>]*class="[^"]*gl-item[^"]*"[^>]*>')
SKU_RE = re.compile(r'data-sku="(\d+)"')
PRICE_RE = re.compile(r'<div class="p-price">.*?<i>([\d.]+)</i>', re.S)
NAME_RE = re.compile(r'<div class="p-name[^"]*">.*?<em>(.*?)</em>', re.S)
SHOP_RE = re.compile(r'<div class="p-shop"[^>]*>.*?<a[^>]*>(.*?)</a>', re.S)
COMMIT_RE = re.compile(r'<div class="p-commit"[^>]*>.*?<a[^>]*>(.*?)</a>', re.S)


def parse_sales(text: str) -> int:
    """'10万+条评价' / '2.3万+人付款' / '500+' -> int"""
    match = re.search(r"([\d.]+)\s*(万)?", text or "")
    if not match:
        return 0
    value = float(match.group(1))
    return int(value * 10000) if match.group(2) else int(value)


class JDAdapter(BaseAdapter):
    platform = "jd"
    label = "京东"
    requires_cookie = False
    cookie_env = "PRICERADAR_JD_COOKIE"
    SEARCH_URL = "https://search.jd.com/Search"

    def search(self, query: FetchQuery) -> list[Product]:
        page = self.fetch(
            self.SEARCH_URL,
            params={"keyword": query.keyword, "enc": "utf-8", "page": 1},
            extra_headers={"Referer": "https://www.jd.com/"},
        )
        if "验证" in page and "gl-item" not in page:
            raise FetchError("京东返回验证码页面，请配置 Cookie 或降低采集频率。")

        blocks = ITEM_SPLIT.split(page)[1:]
        products: list[Product] = []
        for block in blocks:
            sku, price, title = SKU_RE.search(block), PRICE_RE.search(block), NAME_RE.search(block)
            if not (sku and price and title):
                continue
            shop = SHOP_RE.search(block)
            commit = COMMIT_RE.search(block)
            products.append(
                Product(
                    platform="jd",
                    item_id=sku.group(1),
                    title=clean_text(html.unescape(re.sub(r"<[^>]+>", "", title.group(1)))),
                    price=float(price.group(1)),
                    list_price=float(price.group(1)),
                    sales=parse_sales(commit.group(1)) if commit else 0,
                    shop=clean_text(html.unescape(shop.group(1))) if shop else "京东自营",
                    shop_rating=0.0,
                    url=f"https://item.jd.com/{sku.group(1)}.html",
                )
            )
            if len(products) >= query.limit:
                break
        if not products:
            raise FetchError("京东页面结构可能已变更：未解析到商品，请检查选择器。")
        return products
