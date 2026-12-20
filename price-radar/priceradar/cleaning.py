"""数据清洗与去重。

三层规则，逐层收紧：
  1. 有效性：价格为 0 / 标题为空 / 评分越界 → 丢弃（采集失败或解析残缺）；
  2. 重复投放：同平台 + 同标题（去营销词后）+ 同价 → 视为重复铺货，保留首条；
  3. 同款归组：品牌 + 型号一致但平台不同 → 不打散，归为「同款」比价组，
     保留全部报价并标注同款最低价，这是跨平台比价的核心信息。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .models import Product

PROMO_NOISE = re.compile(
    r"【[^】]*】|\[[^\]]*\]|官方正品|顺丰包邮|支持七天无理由|工厂直发|"
    r"百亿补贴|官方旗舰店|京东自营|现货速发|赠运费险"
)
KEEP_CHARS = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")


def normalize_title(title: str) -> str:
    """去掉营销词、标点、大小写差异，得到用于查重的标题指纹。"""
    text = PROMO_NOISE.sub(" ", (title or "").lower())
    return KEEP_CHARS.sub("", text)


@dataclass
class CleanReport:
    raw_count: int = 0
    invalid: list[dict] = field(default_factory=list)
    duplicates: list[dict] = field(default_factory=list)
    group_count: int = 0

    def to_dict(self) -> dict:
        return {
            "raw_count": self.raw_count,
            "invalid_count": len(self.invalid),
            "duplicate_count": len(self.duplicates),
            "unique_count": self.raw_count - len(self.invalid) - len(self.duplicates),
            "group_count": self.group_count,
            "invalid": self.invalid[:10],
            "duplicates": self.duplicates[:10],
        }


def _model_key(product: Product) -> str:
    if product.brand and product.model:
        return f"{product.brand}-{product.model}".lower().replace(" ", "")
    return ""


def clean_products(products: list[Product]) -> tuple[list[Product], CleanReport]:
    report = CleanReport(raw_count=len(products))
    valid: list[Product] = []

    for item in products:
        reason = ""
        if not item.title or not item.title.strip():
            reason = "标题为空"
        elif item.price <= 0:
            reason = "价格无效"
        elif item.price > 1_000_000:
            reason = "价格异常（疑似占位价）"
        elif not (0 <= item.shop_rating <= 5):
            reason = "评分越界"
        if reason:
            report.invalid.append(
                {"platform": item.platform, "title": item.title, "price": item.price, "reason": reason}
            )
            continue
        valid.append(item)

    # 同平台重复铺货
    seen: dict[tuple, Product] = {}
    unique: list[Product] = []
    for item in valid:
        key = (item.platform, normalize_title(item.title), round(item.price, 2))
        if key in seen:
            report.duplicates.append(
                {
                    "platform": item.platform,
                    "title": item.title,
                    "price": item.price,
                    "kept_id": seen[key].item_id,
                    "reason": "同平台同标题同价重复投放",
                }
            )
            continue
        seen[key] = item
        unique.append(item)

    # 跨平台同款归组
    buckets: dict[str, list[Product]] = {}
    for item in unique:
        key = _model_key(item)
        if key:
            buckets.setdefault(key, []).append(item)
    group_index = 0
    for key, members in buckets.items():
        if len(members) < 2:
            continue
        group_index += 1
        group_id = f"G{group_index:02d}"
        cheapest = min(members, key=lambda p: p.price)
        label = f"{members[0].brand} {members[0].model}".strip()
        for member in members:
            member.group_id = group_id
            member.group_label = label
            member.is_group_best = member is cheapest
            member.save_vs_group = round(member.price - cheapest.price, 2)
    report.group_count = group_index

    unique.sort(key=lambda p: p.price)
    for rank, item in enumerate(unique, start=1):
        item.price_rank = rank
    return unique, report
