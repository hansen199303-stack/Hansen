"""内置演示服务：静态页面 + 采集 API。

浏览器里输入关键词点「运行采集」时，前端调用的是本服务：
    POST /api/collect  {"keyword": "...", "platforms": ["jd","tb","pdd"], ...}
服务端直接调用 pipeline.collect，等于「在网页里现场跑脚本」，
不是预先录好的假数据（除了 /api/sample 的初始化示例）。
"""

from __future__ import annotations

import json
import mimetypes
import threading
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .adapters import FetchError
from .pipeline import VERSION, collect
from .models import VALID_PLATFORMS

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
SAMPLE_KEYWORD = "机械键盘"
_SAMPLE_CACHE: dict[str, dict] = {}
_LOCK = threading.Lock()


def load_sample() -> dict:
    with _LOCK:
        if "payload" not in _SAMPLE_CACHE:
            _SAMPLE_CACHE["payload"] = collect(SAMPLE_KEYWORD, source="demo", limit=26)
            _SAMPLE_CACHE["payload"]["meta"]["is_sample"] = True
        return _SAMPLE_CACHE["payload"]


def run_collect(keyword: str, platforms: list[str], source: str, limit: int) -> dict:
    cleaned = [p for p in platforms if p in VALID_PLATFORMS]
    platforms_tuple = tuple(cleaned or VALID_PLATFORMS)
    limit = max(4, min(int(limit or 24), 60))
    return collect(keyword, platforms=platforms_tuple, source=source, limit=limit)


class Handler(SimpleHTTPRequestHandler):
    server_version = f"PriceRadar/{VERSION}"
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    # ---------- 基础工具 ----------
    def _send_json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, message: str, status: int = 400) -> None:
        self._send_json({"ok": False, "error": message}, status)

    def log_message(self, fmt: str, *args) -> None:  # 保持终端干净
        return

    # ---------- 路由 ----------
    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith("/api/"):
            query = dict(urllib.parse.parse_qsl(parsed.query))
            self._handle_api(parsed.path, query, None)
            return
        super().do_GET()

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(body or b"{}")
        except json.JSONDecodeError:
            self._send_error_json("请求体不是合法 JSON")
            return
        self._handle_api(parsed.path, data, data)

    def _handle_api(self, path: str, query: dict, body: dict | None) -> None:
        try:
            if path == "/api/health":
                self._send_json({"ok": True, "version": VERSION, "sample": SAMPLE_KEYWORD})
                return
            if path == "/api/sample":
                payload = load_sample()
                self._send_json({"ok": True, "data": payload})
                return
            if path == "/api/collect":
                source = query.get("source") or "demo"
                keyword = str(query.get("keyword") or "").strip()
                if not keyword:
                    self._send_error_json("请提供 keyword")
                    return
                platforms = query.get("platforms") or list(VALID_PLATFORMS)
                if isinstance(platforms, str):
                    platforms = [p.strip() for p in platforms.split(",") if p.strip()]
                limit = query.get("limit") or 24
                payload = run_collect(keyword, list(platforms), source, int(limit))
                self._send_json({"ok": True, "data": payload})
                return
            self._send_error_json("未知接口", 404)
        except FetchError as exc:
            self._send_error_json(str(exc), 502)
        except (ValueError, TypeError) as exc:
            self._send_error_json(f"参数错误：{exc}", 400)
        except Exception as exc:  # 兜底，避免前端拿到空响应
            self._send_error_json(f"服务端异常：{exc}", 500)


def serve(host: str = "127.0.0.1", port: int = 8770) -> ThreadingHTTPServer:
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    httpd = ThreadingHTTPServer((host, port), Handler)
    return httpd
