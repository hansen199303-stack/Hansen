"""拼多多搜索采集（需登录态 + 风控参数）。

拼多多移动端接口 https://mobile.yangkeduo.com/proxy/api/search 需要
access_token、anti_content 等参数，缺一不可，且随会话刷新；
本适配器只负责「带 Cookie 发请求 + 解析 JSON」，参数缺失时快速失败。

配置：export PRICERADAR_PDD_COOKIE="api_uid=...; PDDAccessToken=..."
"""

from __future__ import annotations

import json
import re

from .base import BaseAdapter, FetchError, FetchQuery, clean_text
from ..models import Product

SEARCH_URL = "https://mobile.yangkeduo.com/proxy/api/search"


def _sales_from_tip(tip: str) -> int:
    match = re.search(r"([\d.]+)\s*(万)?", tip or "")
    if not match:
        return 0
    value = float(match.group(1))
    return int(value * 10000) if match.group(2) else int(value)


class PDDAdapter(BaseAdapter):
    platform = "pdd"
    label = "拼多多"
    requires_cookie = True
    cookie_env = "PRICERADAR_PDD_COOKIE"

    def search(self, query: FetchQuery) -> list[Product]:
        if not self.cookie:
            raise FetchError("拼多多需要登录 Cookie：export PRICERADAR_PDD_COOKIE='...'")
        token = ""
        for part in self.cookie.split(";"):
            if part.strip().startswith("PDDAccessToken="):
                token = part.split("=", 1)[1].strip()
        if not token:
            raise FetchError("Cookie 中缺少 PDDAccessToken，无法调用拼多多搜索接口。")

        body = self.fetch(
            SEARCH_URL,
            params={
                "q": query.keyword,
                "page": 1,
                "size": min(query.limit, 50),
                "access_token": token,
                "pdduid": "0",
            },
            extra_headers={"Referer": "https://mobile.yangkeduo.com/", "Content-Type": "application/json"},
        )
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            raise FetchError("拼多多返回非 JSON（通常是风控验证页）。") from exc

        items = payload.get("items") or payload.get("goods_list") or []
        if not items:
            raise FetchError(f"拼多多接口无商品数据：{payload.get('error_msg') or '接口结构可能变更'}")

        products: list[Product] = []
        for item in items:
            goods = item.get("item_data", item)
            price_cents = goods.get("price") or goods.get("min_on_sale_group_price") or 0
            price = round(float(price_cents) / 100, 2)
            title = clean_text(goods.get("goods_name", ""))
            if not title or price <= 0:
                continue
            item_id = str(goods.get("goods_id", ""))
            products.append(
                Product(
                    platform="pdd",
                    item_id=item_id,
                    title=title,
                    price=price,
                    list_price=round(float(goods.get("market_price") or price_cents) / 100, 2),
                    sales=_sales_from_tip(str(goods.get("sales_tip", ""))),
                    shop=clean_text(goods.get("mall_name", "拼多多店铺")),
                    shop_rating=0.0,
                    url=f"https://mobile.yangkeduo.com/goods.html?goods_id={item_id}",
                )
            )
        return products
