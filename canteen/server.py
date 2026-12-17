"""标准库 HTTP 服务：静态前端 + JSON REST API（无需 Flask 等 Web 框架）。"""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import traceback
from urllib.parse import parse_qs, unquote, urlsplit

from . import __version__
from . import combo_service, dish_service, order_service, stats_service
from .config import Settings
from .db import connection, fetch_one
from .errors import ApiError, bad_request


class CanteenServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, address, handler, settings: Settings):
        self.settings = settings
        super().__init__(address, handler)


def _json_default(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


class CanteenHandler(BaseHTTPRequestHandler):
    server_version = "CanteenNutrition/" + __version__
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------------ utils
    @property
    def settings(self) -> Settings:
        return self.server.settings

    def log_message(self, fmt, *args):
        print(f"[HTTP] {self.address_string()} {fmt % args}", flush=True)

    def _send(self, status: int, body: bytes, content_type: str, cache: str = "no-store"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status: int, payload):
        body = json.dumps(payload, ensure_ascii=False, default=_json_default).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _read_json(self):
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise bad_request("Content-Length 请求头不合法") from exc
        if length <= 0:
            raise bad_request("请求体不能为空")
        if length > 1024 * 1024:
            raise ApiError(413, "PAYLOAD_TOO_LARGE", "请求体过大（最多 1 MB）")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise bad_request("请求体不是合法的 UTF-8 JSON") from exc
        if not isinstance(payload, dict):
            raise bad_request("请求体必须是 JSON 对象")
        return payload

    @staticmethod
    def _single(query: dict, key: str, default: str = "") -> str:
        values = query.get(key)
        return values[-1] if values else default

    def _query_int(self, query: dict, key: str, default=None, minimum=1, maximum=10000000):
        value = self._single(query, key)
        if value == "":
            return default
        try:
            number = int(value)
        except ValueError as exc:
            raise bad_request(f"参数 {key} 必须是整数") from exc
        if number < minimum or number > maximum:
            raise bad_request(f"参数 {key} 必须在 {minimum} 到 {maximum} 之间")
        return number

    # ---------------------------------------------------------------- dispatch
    def _handle(self, method: str):
        try:
            split = urlsplit(self.path)
            path, query = split.path, parse_qs(split.query, keep_blank_values=True)
            if path.startswith("/api/"):
                self._api(method, path, query)
            elif method in ("GET", "HEAD"):
                self._serve_static(path)
            else:
                raise ApiError(405, "METHOD_NOT_ALLOWED", "请求方法不被支持")
        except ApiError as exc:
            self._send_json(exc.status, {"ok": False, "error": {"code": exc.code, "message": exc.message, **({"details": exc.details} if exc.details is not None else {})}})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            try:
                self._send_json(500, {"ok": False, "error": {"code": "INTERNAL_ERROR", "message": "服务器内部错误，请稍后重试"}})
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_GET(self):
        self._handle("GET")

    def do_HEAD(self):
        self._handle("HEAD")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")

    def _ok(self, data, status: int = 200):
        self._send_json(status, {"ok": True, "data": data})

    # ------------------------------------------------------------------ routing
    def _api(self, method: str, path: str, query: dict):
        settings = self.settings
        if method == "GET" and path == "/api/health":
            with connection(settings) as conn:
                info = fetch_one(
                    conn,
                    """SELECT VERSION() AS mysql_version, DATABASE() AS database_name,
                              @@character_set_database AS charset_name,
                              (SELECT COUNT(*) FROM information_schema.VIEWS WHERE TABLE_SCHEMA = DATABASE()) AS view_count,
                              (SELECT COUNT(*) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA = DATABASE()) AS trigger_count""",
                )
            return self._ok({"status": "ok", "application_version": __version__, **info})

        if method == "GET" and path == "/api/categories":
            return self._ok(dish_service.list_categories(settings))

        if path == "/api/dishes":
            if method == "GET":
                category_id = self._query_int(query, "category_id", default=None)
                keyword = self._single(query, "keyword")
                include_inactive = self._single(query, "include_inactive").lower() in ("1", "true", "yes")
                return self._ok(dish_service.list_dishes(
                    settings, category_id=category_id, keyword=keyword, include_inactive=include_inactive
                ))
            if method == "POST":
                return self._ok(dish_service.create_dish(settings, self._read_json()), 201)
            raise ApiError(405, "METHOD_NOT_ALLOWED", "该接口不支持此请求方法")

        match = re.fullmatch(r"/api/dishes/(\d+)", path)
        if match:
            dish_id = int(match.group(1))
            if method == "GET":
                return self._ok(dish_service.get_dish(settings, dish_id))
            if method == "PUT":
                return self._ok(dish_service.update_dish(settings, dish_id, self._read_json()))
            if method == "DELETE":
                return self._ok(dish_service.delete_dish(settings, dish_id))
            raise ApiError(405, "METHOD_NOT_ALLOWED", "该接口不支持此请求方法")

        if path == "/api/combos":
            if method == "GET":
                return self._ok(combo_service.list_combos(settings))
            if method == "POST":
                return self._ok(combo_service.create_combo(settings, self._read_json()), 201)
            raise ApiError(405, "METHOD_NOT_ALLOWED", "该接口不支持此请求方法")

        match = re.fullmatch(r"/api/combos/(\d+)", path)
        if match:
            combo_id = int(match.group(1))
            if method == "GET":
                return self._ok(combo_service.get_combo(settings, combo_id))
            if method == "PUT":
                return self._ok(combo_service.update_combo(settings, combo_id, self._read_json()))
            if method == "DELETE":
                return self._ok(combo_service.delete_combo(settings, combo_id))
            raise ApiError(405, "METHOD_NOT_ALLOWED", "该接口不支持此请求方法")

        if path == "/api/orders":
            if method == "GET":
                limit = self._query_int(query, "limit", default=50, minimum=1, maximum=200)
                return self._ok(order_service.list_orders(settings, limit))
            if method == "POST":
                return self._ok(order_service.create_order(settings, self._read_json()), 201)
            raise ApiError(405, "METHOD_NOT_ALLOWED", "该接口不支持此请求方法")

        match = re.fullmatch(r"/api/orders/(\d+)", path)
        if match and method == "GET":
            return self._ok(order_service.get_order(settings, int(match.group(1))))

        if path == "/api/stats/summary" and method == "GET":
            return self._ok(stats_service.dashboard_summary(settings))
        if path == "/api/stats/sales-ranking" and method == "GET":
            kind = self._single(query, "type", "dish")
            limit = self._query_int(query, "limit", default=10, minimum=1, maximum=100)
            return self._ok(stats_service.sales_ranking(settings, kind, limit))
        if path == "/api/stats/nutrition" and method == "GET":
            kind = self._single(query, "type", "dishes")
            return self._ok(stats_service.nutrition_stats(settings, kind))

        raise ApiError(404, "NOT_FOUND", "接口不存在")

    # ------------------------------------------------------------------- static
    def _serve_static(self, url_path: str):
        static_root = self.settings.static_dir.resolve()
        try:
            relative = unquote(url_path).lstrip("/") or "index.html"
            candidate = (static_root / relative).resolve()
            candidate.relative_to(static_root)
        except (ValueError, OSError):
            raise ApiError(403, "FORBIDDEN", "禁止访问该路径")
        if not candidate.is_file():
            raise ApiError(404, "NOT_FOUND", "静态资源不存在")
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or candidate.suffix in (".js", ".css", ".svg", ".json"):
            content_type += "; charset=utf-8"
        cache = "no-cache" if candidate.suffix in (".html", ".js", ".css") else "public, max-age=3600"
        self._send(200, candidate.read_bytes(), content_type, cache=cache)


def create_server(settings: Settings) -> CanteenServer:
    if not settings.static_dir.is_dir():
        raise RuntimeError(f"前端静态目录不存在：{settings.static_dir}")
    return CanteenServer((settings.app_host, settings.app_port), CanteenHandler, settings)
