"""分析层：评分、推荐标注、趋势聚合、平台横向对比。

性价比评分是加权模型（可解释，便于在页面上展示分项）：
    价值分 = 0.42*价格分 + 0.26*销量分 + 0.20*店铺口碑分 + 0.12*价格稳定性
  - 价格分：在本次采集集合内做 min-max 归一，越便宜越高；
  - 销量分：log10 归一，避免头部爆款把分布压平；
  - 口碑分：店铺评分线性映射（4.2~4.95）；
  - 稳定性：30 天价格序列的变异系数，越稳越高（避免「先涨后降」的假低价）。
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict

from .models import Product, platform_name


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, value))


def _price_score(price: float, low: float, high: float) -> float:
    if high - low <= 0:
        return 0.5
    return _clamp(1 - (price - low) / (high - low))


def _log_score(value: float, low: float, high: float) -> float:
    if value <= 0 or high <= low:
        return 0.0
    return _clamp((math.log10(value + 1) - math.log10(low + 1)) / (math.log10(high + 1) - math.log10(low + 1)))


def _stability(history: list[dict]) -> float:
    prices = [float(point["price"]) for point in history]
    if len(prices) < 3:
        return 1.0
    mean = statistics.fmean(prices)
    if mean <= 0:
        return 1.0
    cv = statistics.pstdev(prices) / mean
    return _clamp(1 - cv / 0.06)


def score_products(products: list[Product]) -> None:
    if not products:
        return
    prices = [p.price for p in products]
    low, high = min(prices), max(prices)
    sales = [p.sales for p in products]
    sales_low, sales_high = min(sales), max(sales)
    median_price = statistics.median(prices)
    sales_p75 = statistics.quantiles(sales, n=4)[2] if len(sales) >= 4 else max(sales)

    for item in products:
        price_part = _price_score(item.price, low, high)
        sales_part = _log_score(item.sales, sales_low, sales_high)
        rating_part = _clamp((item.shop_rating - 4.2) / 0.75) if item.shop_rating > 0 else 0.6
        stable_part = _stability(item.history)
        value = 100 * (0.42 * price_part + 0.26 * sales_part + 0.20 * rating_part + 0.12 * stable_part)

        item.scores = {
            "price": round(price_part * 100, 1),
            "sales": round(sales_part * 100, 1),
            "rating": round(rating_part * 100, 1),
            "stability": round(stable_part * 100, 1),
        }
        item.value_score = round(value, 1)

        badges: list[str] = []
        if item.is_group_best:
            badges.append("同款最低")
        if item.price < median_price * 0.75:
            badges.append(f"低于中位价{round((1 - item.price / median_price) * 100)}%")
        if item.sales >= sales_p75:
            badges.append("高销量")
        if item.shop_rating >= 4.85:
            badges.append("店铺高分")
        if stable_part >= 0.9:
            badges.append("价格稳定")
        if item.price > median_price * 1.3:
            badges.append("溢价提醒")
        if item.shop_rating <= 0:
            badges.append("评分缺失")
        item.badges = badges

    # —— 唯一性推荐位 ——
    by_value = max(products, key=lambda p: p.value_score)
    by_price = min(products, key=lambda p: p.price)
    hot_pool = [p for p in products if p.sales >= statistics.median(sales)] or products
    by_hot = max(hot_pool, key=lambda p: p.sales * (p.shop_rating or 4.5))
    rated_pool = [p for p in products if p.shop_rating > 0] or products
    by_rated = max(rated_pool, key=lambda p: (p.shop_rating, p.sales))

    labels: dict[str, list[str]] = defaultdict(list)
    labels[by_value.item_id].append("性价比之选")
    labels[by_price.item_id].append("全网最低价")
    labels[by_hot.item_id].append("口碑热销")
    if by_rated.shop_rating >= 4.8:
        labels[by_rated.item_id].append("店铺口碑王")
    for item in products:
        item.recommend = " / ".join(dict.fromkeys(labels.get(item.item_id, [])))


def build_stats(products: list[Product]) -> dict:
    if not products:
        return {}
    prices = sorted(p.price for p in products)
    median = round(statistics.median(prices), 2)
    return {
        "count": len(products),
        "min_price": round(prices[0], 2),
        "max_price": round(prices[-1], 2),
        "median_price": median,
        "mean_price": round(statistics.fmean(prices), 2),
        "savings": round(prices[-1] - prices[0], 2),
        "savings_vs_median": round(median - prices[0], 2),
        "savings_pct": round((1 - prices[0] / median) * 100, 1) if median else 0.0,
        "avg_rating": round(statistics.fmean([p.shop_rating for p in products if p.shop_rating > 0] or [0]), 2),
        "total_sales": sum(p.sales for p in products),
        "total_coupon": round(sum(p.coupon for p in products), 1),
    }


def build_platform_stats(products: list[Product]) -> list[dict]:
    buckets: dict[str, list[Product]] = defaultdict(list)
    for item in products:
        buckets[item.platform].append(item)
    rows = []
    for platform, items in buckets.items():
        prices = [p.price for p in items]
        ratings = [p.shop_rating for p in items if p.shop_rating > 0]
        rows.append(
            {
                "platform": platform,
                "platform_name": platform_name(platform),
                "count": len(items),
                "min_price": round(min(prices), 2),
                "avg_price": round(statistics.fmean(prices), 2),
                "avg_rating": round(statistics.fmean(ratings), 2) if ratings else 0.0,
                "sales": sum(p.sales for p in items),
                "best_value": round(max(p.value_score for p in items), 1),
            }
        )
    rows.sort(key=lambda row: row["avg_price"])
    return rows


def build_trend(products: list[Product]) -> dict:
    if not products:
        return {"dates": [], "median": [], "min": [], "max": [], "series": []}
    dates = [point["date"] for point in products[0].history]
    min_series, max_series, median_series = [], [], []
    for idx in range(len(dates)):
        day_prices = [p.history[idx]["price"] for p in products if idx < len(p.history)]
        if not day_prices:
            continue
        min_series.append(round(min(day_prices), 2))
        max_series.append(round(max(day_prices), 2))
        median_series.append(round(statistics.median(day_prices), 2))

    ranked = sorted(products, key=lambda p: -p.value_score)[:5]
    series = [
        {
            "id": item.item_id,
            "title": item.title,
            "platform": item.platform,
            "platform_name": platform_name(item.platform),
            "prices": [point["price"] for point in item.history],
        }
        for item in ranked
    ]
    latest = median_series[-1] if median_series else 0
    first = median_series[0] if median_series else 0
    return {
        "dates": dates,
        "min": min_series,
        "max": max_series,
        "median": median_series,
        "series": series,
        "change_pct": round((latest / first - 1) * 100, 1) if first else 0.0,
    }


def build_groups(products: list[Product]) -> list[dict]:
    buckets: dict[str, list[Product]] = defaultdict(list)
    for item in products:
        if item.group_id:
            buckets[item.group_id].append(item)
    groups = []
    for group_id, members in buckets.items():
        members.sort(key=lambda p: p.price)
        cheapest = members[0]
        dearest = members[-1]
        groups.append(
            {
                "group_id": group_id,
                "label": members[0].group_label,
                "cheapest_id": cheapest.item_id,
                "spread": round(dearest.price - cheapest.price, 2),
                "spread_pct": round((dearest.price / cheapest.price - 1) * 100, 1) if cheapest.price else 0,
                "members": [
                    {
                        "id": p.item_id,
                        "platform": p.platform,
                        "platform_name": platform_name(p.platform),
                        "price": p.price,
                        "url": p.url,
                        "shop": p.shop,
                        "delta": round(p.price - cheapest.price, 2),
                    }
                    for p in members
                ],
            }
        )
    groups.sort(key=lambda g: -g["spread"])
    return groups


def build_insights(products: list[Product], groups: list[dict], platforms: list[dict]) -> list[str]:
    insights: list[str] = []
    if not products:
        return insights
    cheapest = min(products, key=lambda p: p.price)
    median = statistics.median([p.price for p in products])
    insights.append(
        f"最低价 ¥{cheapest.price:.2f}（{platform_name(cheapest.platform)} · {cheapest.shop}），"
        f"比中位价 ¥{median:.2f} 低 {round((1 - cheapest.price / median) * 100, 1)}%。"
    )
    if groups:
        gap = max(groups, key=lambda g: g["spread"])
        insights.append(
            f"{len(groups)} 组跨平台同款，价差最大的是「{gap['label']}」："
            f"最低 ¥{gap['members'][0]['price']:.2f} / 最高 ¥{gap['members'][-1]['price']:.2f}，"
            f"差 ¥{gap['spread']:.2f}（{gap['spread_pct']}%）。"
        )
    if len(platforms) >= 2:
        low_platform, high_platform = platforms[0], platforms[-1]
        diff = round((high_platform["avg_price"] / low_platform["avg_price"] - 1) * 100, 1)
        insights.append(
            f"{low_platform['platform_name']} 均价最低（¥{low_platform['avg_price']:.2f}），"
            f"{high_platform['platform_name']} 均价高 {diff}%；"
            f"但 {high_platform['platform_name']} 平均店铺评分 "
            f"{high_platform['avg_rating']:.2f} vs {low_platform['avg_rating']:.2f}。"
        )
    best = max(products, key=lambda p: p.value_score)
    insights.append(
        f"性价比首选：{best.title[:26]}… 到手 ¥{best.price:.2f}，"
        f"价值分 {best.value_score}（价格 {best.scores['price']} / 销量 {best.scores['sales']} / "
        f"口碑 {best.scores['rating']}）。"
    )
    return insights
