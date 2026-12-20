"""演示数据源：离线可复现的仿真电商数据。

为什么需要它：
  1. 京东/淘宝/拼多多的搜索接口均有强风控（登录态 + 签名 + 滑块），
     没有 Cookie 的机器上真实采集必然失败；
  2. 演示网页需要「输入任意关键词即可现场运行」，且结果要稳定可复现。

因此演示源用「关键词 → 稳定哈希 → 确定性随机」的方式生成一组结构真实
（含跨平台同款、重复投放、脏数据）的记录，完整跑通清洗 / 评分 / 可视化链路。
真实采集走 jd.py / taobao.py / pdd.py，接口与本文件完全一致。
"""

from __future__ import annotations

import hashlib
import random
from datetime import date, timedelta

from .base import BaseAdapter, FetchQuery
from ..models import Product

# 品牌: (名称, 价格档位系数, 型号池)
CATALOG: dict[str, dict] = {
    "键盘": {
        "unit": "把",
        "base": 320,
        "brands": [
            ("Keychron", 2.3, ["K8 Pro", "K2 V2", "Q1 Max"]),
            ("杜伽", 1.7, ["K320", "K620W", "Fusion"]),
            ("罗技", 1.9, ["G613", "G913", "MX Keys"]),
            ("雷蛇", 2.0, ["黑寡妇V4", "猎魂光蛛", "黑寡妇V3"]),
            ("黑爵", 0.85, ["AK820", "AKP815", "K870T"]),
            ("狼蛛", 0.7, ["F87", "F2088", "F3010"]),
        ],
        "specs": ["87键 茶轴 有线", "104键 红轴 三模", "68键 客制化 铝坨坨", "104键 青轴 RGB", "75配列 静音轴"],
    },
    "耳机": {
        "unit": "副",
        "base": 520,
        "brands": [
            ("索尼", 2.4, ["WH-1000XM5", "WF-1000XM5", "WH-CH720N"]),
            ("漫步者", 0.9, ["W820NB", "NeoBuds Pro", "LolliPods"]),
            ("华为", 1.6, ["FreeBuds 6i", "FreeBuds Pro 4", "FreeLace"]),
            ("声阔", 1.2, ["Liberty 4", "Space A40", "Q30"]),
            ("倍思", 0.7, ["W04", "M2s", "Storm 3"]),
        ],
        "specs": ["主动降噪 蓝牙5.4", "Hi-Res 金标 LDAC", "开放式 挂耳", "入耳式 长续航 40h"],
    },
    "手机": {
        "unit": "台",
        "base": 2800,
        "brands": [
            ("小米", 1.15, ["15 Pro", "14 Ultra", "Redmi K80"]),
            ("华为", 1.65, ["Mate 70", "Pura 70", "nova 13"]),
            ("一加", 1.3, ["13", "Ace 5 Pro", "12"]),
            ("iQOO", 1.2, ["13", "Neo10 Pro", "Z9 Turbo"]),
            ("realme", 0.95, ["GT7 Pro", "Neo7", "12 Pro"]),
        ],
        "specs": ["12GB+256GB", "16GB+512GB", "12GB+512GB", "16GB+1TB"],
    },
    "笔记本": {
        "unit": "台",
        "base": 5200,
        "brands": [
            ("联想", 1.2, ["小新Pro16", "ThinkBook 14+", "拯救者Y7000P"]),
            ("华硕", 1.25, ["天选5 Pro", "灵耀14", "无畏Pro15"]),
            ("惠普", 1.05, ["星Book Pro", "战66", "暗影精灵10"]),
            ("机械革命", 0.9, ["极光X", "无界14", "蛟龙16"]),
        ],
        "specs": ["R7-8845H 16G 1T", "i7-14650HX 32G 1T", "Ultra5 16G 512G", "i5-13500H 16G 1T"],
    },
    "咖啡": {
        "unit": "袋",
        "base": 68,
        "brands": [
            ("三顿半", 1.6, ["数字咖啡 1-6号", "超即溶 联名款", "冷萃液"]),
            ("雀巢", 1.0, ["金牌冻干", "醇品速溶", "馆藏系列"]),
            ("隅田川", 0.9, ["鲜萃胶囊", "挂耳礼盒", "意式拼配"]),
            ("永璞", 1.2, ["冷萃浓缩", "闪萃胶囊", "云南高地"]),
        ],
        "specs": ["36颗装 混合风味", "24颗装 深烘", "10条装 挂耳", "250g 咖啡豆"],
    },
    "跑鞋": {
        "unit": "双",
        "base": 460,
        "brands": [
            ("李宁", 1.2, ["赤兔7 Pro", "飞电4", "超轻21"]),
            ("安踏", 1.1, ["马赫5", "C202 5", "冠军跑鞋"]),
            ("特步", 1.0, ["160X 5.0", "两千公里", "减震旋"]),
            ("耐克", 1.8, ["Pegasus 41", "Vaporfly 3", "Structure 25"]),
        ],
        "specs": ["42码 竞速碳板", "43码 缓震训练", "41码 透气网面", "44码 全掌气垫"],
    },
}

DEFAULT_CATALOG = {
    "unit": "件",
    "base": 199,
    "brands": [
        ("小米", 1.1, ["标准版", "Pro", "Max"]),
        ("华为", 1.4, ["标准版", "Pro", "Ultra"]),
        ("绿联", 0.75, ["基础款", "升级款", "旗舰款"]),
        ("倍思", 0.8, ["Lite", "Air", "Plus"]),
        ("飞利浦", 1.0, ["经典款", "2024款", "尊享版"]),
    ],
    "specs": ["官方标配", "升级套装", "礼盒装", "2025 新款"],
}

PLATFORM_TITLE = {
    "jd": "【{brand}京东自营】{brand} {model} {kw} {spec} {color} 官方正品",
    "tb": "{brand} {model} {kw} {spec} {color} 顺丰包邮 支持七天无理由",
    "pdd": "【百亿补贴】{brand} {model} {kw} {spec} {color} 工厂直发",
}

PLATFORM_PRICE = {"jd": 1.07, "tb": 0.99, "pdd": 0.91}
PLATFORM_RATING = {"jd": (4.72, 4.95), "tb": (4.55, 4.90), "pdd": (4.45, 4.86)}
COLORS = ["曜石黑", "月光白", "雾霾蓝", "奶茶杏", "深空灰"]
CITIES = ["深圳", "东莞", "杭州", "广州", "苏州", "成都"]

PLATFORM_HOST = {
    "jd": "https://item.jd.com/{id}.html",
    "tb": "https://item.taobao.com/item.htm?id={id}",
    "pdd": "https://mobile.yangkeduo.com/goods.html?goods_id={id}",
}


def detect_category(keyword: str) -> tuple[str, dict]:
    for name, cfg in CATALOG.items():
        if name in keyword:
            return name, cfg
    return "通用", DEFAULT_CATALOG


def _seed(*parts: str) -> int:
    digest = hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def _shop_name(platform: str, brand: str, category: str, rng: random.Random) -> str:
    if platform == "jd":
        suffix = rng.choice(["京东自营旗舰店", "官方旗舰店", "自营专区"])
    elif platform == "tb":
        suffix = rng.choice(["官方旗舰店", f"{rng.choice(CITIES)}数码专营店", "品牌直营店"])
    else:
        suffix = rng.choice(["官方旗舰店", "百亿补贴直营", "工厂直营店"])
    return f"{brand}{suffix}"


def _price_history(price: float, days: int, rng: random.Random) -> list[dict]:
    """生成 30 天价格序列：随机游走 + 周期性促销回撤，末点锚定当前到手价。"""
    factors = [1.0]
    for _ in range(1, days):
        factors.append(factors[-1] * (1 + rng.uniform(-0.012, 0.012)))
    for idx in range(2, days, 9):  # 大促节点：价格短暂下探
        factors[idx] *= 0.955
    scale = price / factors[-1]
    start = date.today() - timedelta(days=days - 1)
    return [
        {"date": (start + timedelta(days=i)).isoformat(), "price": round(value * scale, 2)}
        for i, value in enumerate(factors)
    ]


class DemoAdapter(BaseAdapter):
    """跨平台演示适配器：一次调用产出 京东/淘宝/拼多多 三个平台的记录。"""

    platform = "demo"
    label = "演示数据源"
    requires_cookie = False

    def __init__(self, platforms: tuple[str, ...] = ("jd", "tb", "pdd"), **kwargs) -> None:
        super().__init__(**kwargs)
        self.platforms = tuple(p for p in platforms if p in PLATFORM_PRICE) or ("jd", "tb", "pdd")

    def search(self, query: FetchQuery) -> list[Product]:
        keyword = query.keyword.strip()
        category, cfg = detect_category(keyword)
        base_seed = _seed(keyword, *self.platforms)
        rng = random.Random(base_seed)

        model_count = max(4, min(round(max(query.limit, 6) / 1.6), 16))
        # 型号不重复：把所有 (品牌, 型号) 组合打乱后取前 N 个，
        # 避免同一个型号被当成多款商品，同款比价组才有意义。
        combos = [
            (brand, tier, model)
            for brand, tier, models in cfg["brands"]
            for model in models
        ]
        rng.shuffle(combos)
        products: list[Product] = []

        for index, (brand, tier, model) in enumerate(combos[:model_count]):
            local = random.Random(base_seed + index * 7919)
            spec = local.choice(cfg["specs"])
            color = local.choice(COLORS)
            base_price = cfg["base"] * tier * local.uniform(0.85, 1.22)

            # 同一型号出现在 1~3 个平台，价格随平台系数浮动
            wanted = local.choice([3, 3, 3, 2, 2, 1])
            platforms = local.sample(list(self.platforms), k=min(wanted, len(self.platforms)))
            for platform in platforms:
                drift = random.Random(_seed(keyword, model, platform, str(index))).uniform(0.975, 1.035)
                price = round(base_price * PLATFORM_PRICE[platform] * drift, 2)
                price = round(price, 0) - 0.1 if price > 50 else round(price, 1)
                discount = local.uniform(0.08, 0.32)
                list_price = round(price / (1 - discount), 2)
                coupon = round(price * local.uniform(0.02, 0.07), 1)
                lo, hi = PLATFORM_RATING[platform]
                sales = int(local.lognormvariate(7.6, 1.05))
                if platform == "pdd":
                    sales = int(sales * 1.4)
                title = PLATFORM_TITLE[platform].format(
                    brand=brand, model=model, kw=keyword, spec=spec, color=color
                )
                item_id = str(_seed(keyword, platform, model, str(index)))[:11]
                products.append(
                    Product(
                        platform=platform,
                        item_id=item_id,
                        title=title,
                        price=price,
                        list_price=list_price,
                        sales=max(sales, 28),
                        shop=_shop_name(platform, brand, category, local),
                        shop_rating=round(local.uniform(lo, hi), 2),
                        url=PLATFORM_HOST[platform].format(id=item_id),
                        brand=brand,
                        model=model,
                        coupon=coupon,
                        shipping="包邮" if local.random() > 0.15 else "运费¥6",
                        history=_price_history(price, 30, random.Random(_seed(keyword, item_id, "h"))),
                    )
                )

        # —— 故意注入脏数据，验证清洗链路 ——
        if products:
            junk_title = products[0]
            duplicate = Product(
                platform=junk_title.platform,
                item_id=junk_title.item_id,
                title=junk_title.title,
                price=junk_title.price,
                list_price=junk_title.list_price,
                sales=junk_title.sales,
                shop=junk_title.shop,
                shop_rating=junk_title.shop_rating,
                url=junk_title.url,
                brand=junk_title.brand,
                model=junk_title.model,
                coupon=junk_title.coupon,
                history=junk_title.history,
            )
            products.append(duplicate)  # 同平台同标题同价：重复投放
            products.append(
                Product(
                    platform="tb",
                    item_id="0",
                    title="",
                    price=0.0,
                    list_price=0.0,
                    sales=0,
                    shop="",
                    shop_rating=0.0,
                    url="",
                )
            )  # 解析失败：标题为空、价格为 0

        rng.shuffle(products)
        return products
