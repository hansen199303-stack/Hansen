#!/usr/bin/env python3
"""PriceRadar 命令行入口。

用法示例：
    python cli.py search "机械键盘"
    python cli.py search "降噪耳机" --platforms jd,tb --limit 30 --json out.json
    python cli.py search "机械键盘" --source live --md report.md
    python cli.py serve --port 8770
"""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from priceradar import analysis, pipeline, render
from priceradar.adapters import FetchError
from priceradar.models import VALID_PLATFORMS
from priceradar.pipeline import DEFAULT_PLATFORMS, VERSION

ROOT = Path(__file__).resolve().parent
COMMANDS = {"search", "serve", "build-web", "version"}


def _write(path: str, content: str) -> None:
    target = Path(path)
    if target.parent and not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    print(f"已写入 {target}  ({len(content):,} 字符)")


def _resort(payload: dict, mode: str) -> None:
    if mode == "price":
        return
    keys = {
        "value": lambda p: (-p["value_score"], p["price"]),
        "sales": lambda p: (-p["sales"], p["price"]),
        "rating": lambda p: (-p["shop_rating"], p["price"]),
    }
    payload["products"].sort(key=keys[mode])
    for index, item in enumerate(payload["products"], start=1):
        item["display_rank"] = index


def cmd_search(args: argparse.Namespace) -> int:
    platforms = tuple(p.strip() for p in args.platforms.split(",") if p.strip())
    invalid = [p for p in platforms if p not in VALID_PLATFORMS]
    if invalid:
        print(f"未知平台：{', '.join(invalid)}（可选 {', '.join(VALID_PLATFORMS)}）", file=sys.stderr)
        return 2
    try:
        payload = pipeline.collect(
            keyword=args.keyword,
            platforms=platforms or DEFAULT_PLATFORMS,
            source=args.source,
            limit=args.limit,
            timeout=args.timeout,
            retries=args.retries,
            qps=args.qps,
        )
    except FetchError as exc:
        print(f"采集失败：{exc}", file=sys.stderr)
        if args.source == "live":
            print("提示：真实平台需要登录 Cookie，或改用 --source demo 查看完整链路。", file=sys.stderr)
        return 1

    _resort(payload, args.sort)
    if not args.quiet:
        print(render.render_terminal(payload, color=not args.no_color))

    if args.json:
        _write(args.json, json.dumps(payload, ensure_ascii=False, indent=2))
    if args.md:
        _write(args.md, render.render_markdown(payload))
    if args.csv:
        _write(args.csv, render.render_csv(payload))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from priceradar.server import serve

    httpd = serve(args.host, args.port)
    url = f"http://{args.host}:{args.port}/"
    print(f"PriceRadar 演示服务已启动：{url}")
    print("接口：GET /api/health · GET /api/sample · POST /api/collect · Ctrl+C 退出")
    if args.open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.server_close()
    return 0


def cmd_build_web(_: argparse.Namespace) -> int:
    payload = pipeline.collect("机械键盘", source="demo", limit=26)
    payload["meta"]["is_sample"] = True
    js = (
        "/* 由 `python cli.py build-web` 生成：网页初始化示例（离线可直接打开）。 */\n"
        "window.__SAMPLE__ = "
        + json.dumps(payload, ensure_ascii=False, indent=2)
        + ";\n"
    )
    _write(str(ROOT / "web" / "sample-data.js"), js)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="price-radar",
        description="PriceRadar · 电商商品价格采集与对比（多平台 / 清洗去重 / 性价比评分 / 趋势图）",
    )
    parser.add_argument("--version", action="version", version=f"PriceRadar {VERSION}")
    sub = parser.add_subparsers(dest="command")

    search = sub.add_parser("search", help="按关键词采集并对比商品")
    search.add_argument("keyword", help="搜索关键词，如 机械键盘")
    search.add_argument("--source", default="demo", choices=["demo", "live"],
                        help="demo=离线确定性数据（默认）；live=真实平台，需 Cookie")
    search.add_argument("--platforms", default="jd,tb,pdd", help="平台，逗号分隔：jd,tb,pdd")
    search.add_argument("--limit", type=int, default=24, help="每平台采集条数上限")
    search.add_argument("--sort", default="price", choices=["price", "value", "sales", "rating"],
                        help="展示排序（默认价格升序）")
    search.add_argument("--json", help="导出完整 JSON")
    search.add_argument("--md", help="导出 Markdown 报告")
    search.add_argument("--csv", help="导出 CSV")
    search.add_argument("--no-color", action="store_true", help="关闭终端颜色")
    search.add_argument("--quiet", action="store_true", help="不打印表格，仅导出文件")
    search.add_argument("--timeout", type=float, default=8.0)
    search.add_argument("--retries", type=int, default=2)
    search.add_argument("--qps", type=float, default=1.0, help="请求频率（次/秒）")
    search.set_defaults(func=cmd_search)

    serve_cmd = sub.add_parser("serve", help="启动演示网页与采集 API")
    serve_cmd.add_argument("--host", default="127.0.0.1")
    serve_cmd.add_argument("--port", type=int, default=8770)
    serve_cmd.add_argument("--open", action="store_true", help="自动打开浏览器")
    serve_cmd.set_defaults(func=cmd_serve)

    build = sub.add_parser("build-web", help="重新生成网页初始化示例数据")
    build.set_defaults(func=cmd_build_web)

    sub.add_parser("version", help="显示版本").set_defaults(func=lambda _: print(f"PriceRadar {VERSION}") or 0)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and not argv[0].startswith("-") and argv[0] not in COMMANDS:
        argv.insert(0, "search")  # 允许 `python cli.py "机械键盘"`
    if not argv:
        argv = ["--help"]
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    return args.func(args) or 0


if __name__ == "__main__":
    raise SystemExit(main())
