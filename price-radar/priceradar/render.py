"""渲染层：终端表格 / Markdown / CSV。

刻意不依赖第三方库（rich、pandas 等），保证 `python cli.py` 在任何
只有标准库的环境里都能直接跑起来；CJK 字符按双宽计算，表格不会错位。
"""

from __future__ import annotations

import csv
import io
import unicodedata

RESET = "\033[0m"
DIM = "\033[2m"
BOLD = "\033[1m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
MAGENTA = "\033[35m"
GREY = "\033[90m"

SPARK = "▁▂▃▄▅▆▇█"


def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _truncate(text: str, limit: int) -> str:
    if _width(text) <= limit:
        return text
    out, used = "", 0
    for ch in text:
        step = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if used + step > limit - 1:
            break
        out += ch
        used += step
    return out + "…"


def _pad(text: str, limit: int, align: str = "left") -> str:
    text = _truncate(text, limit)
    gap = max(0, limit - _width(text))
    return (" " * gap + text) if align == "right" else (text + " " * gap)


def _paint(text: str, color: str, enabled: bool) -> str:
    return f"{color}{text}{RESET}" if enabled else text


def _sparkline(values: list[float], width: int = 44) -> str:
    if not values:
        return ""
    if len(values) > width:
        step = len(values) / width
        values = [values[min(int(i * step), len(values) - 1)] for i in range(width)]
    low, high = min(values), max(values)
    if high - low < 1e-9:
        return SPARK[3] * len(values)
    return "".join(SPARK[min(len(SPARK) - 1, int((v - low) / (high - low) * (len(SPARK) - 1)))] for v in values)


def _bar(price: float, low: float, high: float, width: int = 10) -> str:
    if high - low <= 0:
        filled = width // 2
    else:
        filled = max(1, round((price - low) / (high - low) * width))
    return "█" * filled + "·" * (width - filled)


def _rule(width: int, char: str = "─") -> str:
    return char * width


def render_terminal(payload: dict, color: bool = True) -> str:
    meta = payload["meta"]
    products = payload["products"]
    stats = payload["stats"]
    clean = payload["clean"]
    lines: list[str] = []

    title = f" PriceRadar 价格雷达 · {meta['keyword']} "
    lines.append(_paint("┌" + "─" * 78 + "┐", CYAN, color))
    lines.append(
        _paint("│", CYAN, color)
        + _pad(_paint(title, BOLD, color), 78)
        + _paint("│", CYAN, color)
    )
    lines.append(
        _paint("│", CYAN, color)
        + _pad(
            f" 数据源 {meta['source_label']}  平台 {'/'.join(meta['platform_names'])}"
            f"  耗时 {meta['elapsed_ms']}ms",
            78,
        )
        + _paint("│", CYAN, color)
    )
    lines.append(
        _paint("│", CYAN, color)
        + _pad(
            f" 采集 {clean['raw_count']} 条 → 清洗后 {clean['unique_count']} 条 "
            f"（去重 {clean['duplicate_count']} / 无效 {clean['invalid_count']}）"
            f" · 同款 {clean['group_count']} 组",
            78,
        )
        + _paint("│", CYAN, color)
    )
    lines.append(_paint("└" + "─" * 78 + "┘", CYAN, color))

    if meta["errors"]:
        for err in meta["errors"]:
            lines.append(_paint(f"  ! {err['platform_name']} 采集失败：{err['message']}", RED, color))

    if not products:
        lines.append("  无可用数据。")
        return "\n".join(lines)

    widths = [3, 30, 6, 9, 11, 7, 8, 7, 26]
    header = ["#", "商品", "平台", "到手价", "价格分布", "销量", "店铺评分", "价值分", "标注"]
    lines.append("")
    lines.append(_paint("  " + " ".join(_pad(h, w) for h, w in zip(header, widths)), GREY, color))

    low, high = stats["min_price"], stats["max_price"]
    for item in products:
        parts: list[str] = []
        if item["recommend"]:
            parts.append(item["recommend"])
        for badge in item["badges"]:
            if len(parts) >= 3:
                break
            if badge in item["recommend"]:
                continue
            parts.append(badge)
        tag_text = " · ".join(parts)
        price_color = GREEN if item["price"] == low else (RED if item["price"] > stats["median_price"] * 1.25 else YELLOW)
        row = [
            _pad(str(item["price_rank"]), widths[0], "right"),
            _pad(item["title"], widths[1]),
            _pad(item["platform_name"], widths[2]),
            _pad(f"¥{item['price']:.2f}", widths[3], "right"),
            _pad(_bar(item["price"], low, high, widths[4]), widths[4]),
            _pad(f"{item['sales']:,}", widths[5], "right"),
            _pad(f"{item['shop_rating']:.2f}" if item["shop_rating"] else "—", widths[6], "right"),
            _pad(f"{item['value_score']:.0f}", widths[7], "right"),
            _pad(tag_text, widths[8]),
        ]
        line = "  " + row[0] + " " + row[1] + " " + row[2] + " "
        line += _paint(row[3], price_color, color) + " "
        line += _paint(row[4], MAGENTA if item["price"] == low else GREY, color) + " "
        line += row[5] + " " + row[6] + " "
        line += _paint(row[7], GREEN if item["value_score"] >= 75 else "", color)
        line += " " + _paint(row[8], GREEN, color)
        lines.append(line)

    groups = payload["groups"]
    if groups:
        lines.append("")
        lines.append(_paint("  同款跨平台比价", BOLD + CYAN, color))
        for group in groups[:4]:
            cheapest = group["members"][0]
            lines.append(
                f"  · {group['label']}　{_paint('最低 ¥%.2f / %s' % (cheapest['price'], cheapest['platform_name']), GREEN, color)}"
                f"　价差 ¥{group['spread']:.2f}（{group['spread_pct']}%）"
            )
            for member in group["members"]:
                mark = "★" if member["id"] == group["cheapest_id"] else " "
                lines.append(
                    _paint(
                        f"      {mark} {member['platform_name']:<4} ¥{member['price']:>8.2f}"
                        f"  {'—' if not member['delta'] else '+%.2f' % member['delta']}  {member['shop']}",
                        DIM if member["id"] != group["cheapest_id"] else "",
                        color,
                    )
                )

    lines.append("")
    lines.append(_paint("  市场趋势（30 天中位价）", BOLD + CYAN, color))
    trend = payload["trend"]
    spark = _sparkline(trend["median"], 56)
    lines.append(
        f"  {_paint(spark, MAGENTA, color)}  {trend['change_pct']:+.1f}%  "
        f"¥{trend['median'][0]:.0f} → ¥{trend['median'][-1]:.0f}"
    )

    lines.append("")
    lines.append(_paint("  推荐与结论", BOLD + CYAN, color))
    rec = payload["recommendations"]
    for key, label in (("best_value", "性价比之选"), ("lowest", "全网最低价"), ("top_rated", "店铺口碑")):
        pick = rec.get(key)
        if not pick:
            continue
        lines.append(
            f"  · {_paint(label, YELLOW, color)}：{pick['title'][:34]}  "
            f"¥{pick['price']:.2f}  {pick['platform_name']}  价值分 {pick['value_score']:.0f}"
        )
    for insight in payload["insights"]:
        lines.append(f"  · {insight}")

    lines.append("")
    lines.append(_paint(f"  复现命令：{meta['command']}", GREY, color))
    return "\n".join(lines)


def render_markdown(payload: dict) -> str:
    meta = payload["meta"]
    stats = payload["stats"]
    clean = payload["clean"]
    out = [
        f"# 价格雷达报告 · {meta['keyword']}",
        "",
        f"- 数据源：{meta['source_label']}",
        f"- 平台：{' / '.join(meta['platform_names'])}",
        f"- 采集时间：{meta['generated_at']}",
        f"- 采集 {clean['raw_count']} 条 → 清洗后 {clean['unique_count']} 条"
        f"（去重 {clean['duplicate_count']}，无效 {clean['invalid_count']}）",
        f"- 价格区间：¥{stats['min_price']:.2f} ~ ¥{stats['max_price']:.2f}，中位价 ¥{stats['median_price']:.2f}",
        "",
        "## 商品对比（按价格升序）",
        "",
        "| # | 商品 | 平台 | 到手价 | 销量 | 店铺评分 | 价值分 | 标注 |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for item in payload["products"]:
        title = item["title"].replace("|", "/")
        out.append(
            f"| {item['price_rank']} | [{title}]({item['url']}) | {item['platform_name']} | "
            f"¥{item['price']:.2f} | {item['sales']:,} | {item['shop_rating']:.2f} | "
            f"{item['value_score']:.0f} | {item['recommend'] or ' '.join(item['badges'])} |"
        )

    if payload["groups"]:
        out += ["", "## 同款跨平台比价", ""]
        for group in payload["groups"]:
            out.append(f"### {group['label']}（价差 ¥{group['spread']:.2f} / {group['spread_pct']}%）")
            out.append("")
            out.append("| 平台 | 价格 | 差价 | 店铺 |")
            out.append("| --- | ---: | ---: | --- |")
            for member in group["members"]:
                out.append(
                    f"| {member['platform_name']} | ¥{member['price']:.2f} | "
                    f"{'最低' if not member['delta'] else '+%.2f' % member['delta']} | {member['shop']} |"
                )
            out.append("")

    out += ["", "## 结论", ""]
    out += [f"- {line}" for line in payload["insights"]]
    out += ["", f"复现：`{meta['command']}`", ""]
    return "\n".join(out)


def render_csv(payload: dict) -> str:
    buffer = io.StringIO()
    fields = [
        "price_rank", "platform_name", "title", "price", "list_price", "coupon", "sales",
        "shop", "shop_rating", "value_score", "recommend", "badges", "group_id", "group_label",
        "is_group_best", "url",
    ]
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for item in payload["products"]:
        row = dict(item)
        row["badges"] = " ".join(item["badges"])
        writer.writerow(row)
    return buffer.getvalue()
