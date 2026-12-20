"""数据模型：统一各平台采集结果的字段口径。

所有适配器（真实平台 / 演示源）最终都产出 Product，后续清洗、评分、
可视化只依赖这份统一模型，从而做到「采集层可替换、分析层稳定」。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

PLATFORM_META = {
    "jd": {"name": "京东", "short": "JD", "color": "#e8433f"},
    "tb": {"name": "淘宝", "short": "TB", "color": "#f97316"},
    "pdd": {"name": "拼多多", "short": "PDD", "color": "#ef4444"},
}

VALID_PLATFORMS = tuple(PLATFORM_META)


def platform_name(key: str) -> str:
    return PLATFORM_META.get(key, {}).get("name", key)


@dataclass
class Product:
    """一条商品记录（到手价口径）。"""

    platform: str
    item_id: str
    title: str
    price: float
    list_price: float
    sales: int
    shop: str
    shop_rating: float
    url: str
    brand: str = ""
    model: str = ""
    coupon: float = 0.0
    shipping: str = "包邮"
    history: list[dict] = field(default_factory=list)

    # —— 以下字段由清洗 / 分析阶段回填 ——
    group_id: str = ""
    group_label: str = ""
    price_rank: int = 0
    value_score: float = 0.0
    scores: dict = field(default_factory=dict)
    badges: list = field(default_factory=list)
    recommend: str = ""
    is_group_best: bool = False
    save_vs_group: float = 0.0

    def to_dict(self) -> dict:
        data = asdict(self)
        data["platform_name"] = platform_name(self.platform)
        return data

    @property
    def history_prices(self) -> list[float]:
        return [float(p["price"]) for p in self.history]
