"""采集编排：适配器 → 清洗 → 评分 → 聚合，输出一份可直接渲染的载荷。

这一层是 CLI 与 Web API 共用的唯一入口，保证「命令行看到的」与
「网页现场跑出来的」是同一套逻辑、同一份结构。
"""

from __future__ import annotations

import time
from datetime import datetime

from . import analysis
from .adapters import FetchError, FetchQuery, SOURCE_LABEL, build_adapters
from .cleaning import clean_products
from .models import Product, platform_name

VERSION = "1.0.0"
DEFAULT_PLATFORMS = ("jd", "tb", "pdd")


def _brief(item: Product) -> dict:
    """给「数据示例」面板用的精简记录。"""
    return {
        "platform": item.platform,
        "platform_name": platform_name(item.platform),
        "title": item.title,
        "price": item.price,
        "sales": item.sales,
        "shop": item.shop,
        "shop_rating": item.shop_rating,
        "url": item.url,
    }


def collect(
    keyword: str,
    platforms: tuple[str, ...] = DEFAULT_PLATFORMS,
    source: str = "demo",
    limit: int = 24,
    timeout: float = 8.0,
    retries: int = 2,
    qps: float = 1.0,
) -> dict:
    keyword = (keyword or "").strip()
    if not keyword:
        raise ValueError("关键词不能为空")
    started = time.perf_counter()

    adapters = build_adapters(source, platforms, timeout=timeout, retries=retries, qps=qps)
    raw: list[Product] = []
    errors: list[dict] = []
    for adapter in adapters:
        try:
            raw.extend(adapter.search(FetchQuery(keyword=keyword, limit=limit)))
        except FetchError as exc:
            errors.append({"platform": adapter.platform, "platform_name": adapter.label, "message": str(exc)})

    if not raw:
        detail = "；".join(f"{e['platform_name']}: {e['message']}" for e in errors) or "无数据返回"
        raise FetchError(f"未获取到任何商品。{detail}")

    products, report = clean_products(raw)
    analysis.score_products(products)
    platforms_stats = analysis.build_platform_stats(products)
    groups = analysis.build_groups(products)
    trend = analysis.build_trend(products)
    stats = analysis.build_stats(products)
    insights = analysis.build_insights(products, groups, platforms_stats)

    best_value = max(products, key=lambda p: p.value_score) if products else None
    lowest = products[0] if products else None
    highest_rating = max(products, key=lambda p: (p.shop_rating, p.sales)) if products else None
    payload = {
        "meta": {
            "keyword": keyword,
            "platforms": list(platforms),
            "platform_names": [platform_name(p) for p in platforms],
            "source": source,
            "source_label": SOURCE_LABEL.get(source, source),
            "limit": limit,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            "version": VERSION,
            "command": 'python cli.py search "{}" --source {} --platforms {} --limit {}'.format(
                keyword, source, ",".join(platforms), limit
            ),
            "errors": errors,
        },
        "samples": {
            "raw": [_brief(item) for item in raw[:8]],
            "cleaned": [_brief(item) for item in products[:3]],
            "raw_total": len(raw),
        },
        "clean": report.to_dict(),
        "products": [item.to_dict() for item in products],
        "stats": stats,
        "platforms": platforms_stats,
        "trend": trend,
        "groups": groups,
        "insights": insights,
        "recommendations": {
            "best_value": _pick(best_value),
            "lowest": _pick(lowest),
            "top_rated": _pick(highest_rating),
        },
    }
    return payload


def _pick(item: Product | None) -> dict | None:
    if item is None:
        return None
    return {
        "id": item.item_id,
        "title": item.title,
        "price": item.price,
        "platform": item.platform,
        "platform_name": platform_name(item.platform),
        "shop": item.shop,
        "value_score": item.value_score,
        "shop_rating": item.shop_rating,
        "sales": item.sales,
        "url": item.url,
    }
