"""HTTP 服务层：标准库 http.server + JSON API + 静态资源。

没有 Flask、没有 FastAPI、没有 uvicorn。原因很实际：
这是个要发给别人双击就能跑的桌面工具，多一个依赖就多一批"装不上"的用户。
标准库够用，而且十年后还能跑。
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import threading
import time
import traceback
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import ai, analyzer, backgrounds, extractors, paths, store, wininfo
from .knowledge import get_kb

UI_DIR = paths.ui_dir()
MAX_BODY = 256 * 1024 * 1024  # 256MB，够放一份内核转储

_MIME_OVERRIDES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}

SAMPLES = [
    {
        "label": "蓝屏 0x0000000A",
        "text": "今天开机没多久就蓝屏了，屏幕上写着 STOP: 0x0000000A (0x0000000000000008, 0x0000000000000002, 0x0000000000000000, 0xFFFFF80012345678) IRQL_NOT_LESS_OR_EQUAL",
    },
    {
        "label": "权限被拒绝 5",
        "text": "删文件的时候提示：错误 0x80070005 拒绝访问。文件在 D:\\备份\\2024 里面，是只读还是被占用了？",
    },
    {
        "label": "安装失败 0x80040154",
        "text": "装一个老软件，报错 0x80040154 没有注册类，双击就弹这个框，装不上。",
    },
    {
        "label": "开机进不去系统",
        "text": "昨天更新完，今天开机卡在主板 logo，进不去系统，只能进恢复环境，反复重启都是这样。",
    },
    {
        "label": "事件 41 意外关机",
        "text": "事件查看器里天天有 Kernel-Power 事件 41，还有 6008，电脑用着用着自己就重启了，有时候一天两次。",
    },
    {
        "label": "缺 VCRUNTIME140.dll",
        "text": "打开游戏提示 无法启动此程序，因为计算机中丢失 VCRUNTIME140.dll。尝试重新安装该程序以解决此问题。",
    },
    {
        "label": "游戏闪退 DXGI",
        "text": "玩游戏玩到一半突然闪退，日志里写着 DXGI_ERROR_DEVICE_REMOVED 0x887A0005，显卡是 4060。",
    },
    {
        "label": "虚幻引擎崩溃",
        "text": "LowLevelFatalError [File:D:\\build\\Engine\\Source\\Runtime\\RenderCore\\Private\\RenderingThread.cpp] [Line: 1234] Unhandled Exception: EXCEPTION_ACCESS_VIOLATION reading address 0x00000000",
    },
    {
        "label": "软件报 .NET 异常",
        "text": "打开软件弹窗：System.DllNotFoundException: 无法加载 DLL“xxx.dll”: 找不到指定的模块。 (异常来自 HRESULT:0x8007007E)",
    },
]


# ----------------------------------------------------------------- 窗口存活检测
# 为什么用心跳而不是进程树：
# Edge/Chrome 的 --app 启动进程常常把请求转交给已有的浏览器实例后立刻退出，
# 于是 Popen.poll() 马上返回"已结束"，而后台服务会误以为窗口关了，跟着退出。
# 实测就是这个现象。所以判活必须由页面自己发信号：页面活着 → 心跳在；窗口关掉 → 心跳停。
_heartbeat = {"ts": time.time(), "count": 0}
_heartbeat_lock = threading.Lock()


_first_heartbeat_logged = False


def touch_heartbeat() -> None:
    global _first_heartbeat_logged
    with _heartbeat_lock:
        _heartbeat["ts"] = time.time()
        _heartbeat["count"] = int(_heartbeat["count"]) + 1
        if not _first_heartbeat_logged:
            _first_heartbeat_logged = True
            print("界面已连接（首次心跳）")


def seconds_since_heartbeat() -> float:
    with _heartbeat_lock:
        return time.time() - float(_heartbeat["ts"])


def heartbeat_count() -> int:
    """页面总共发过多少次心跳。

    为什么需要计数器：判断"界面到底连上过没有"不能靠采样时间——
    如果心跳间隔比采样间隔长，采样永远看不到"刚发过"，就会误判成没连上。
    计数只增不减，与时序无关。
    """
    with _heartbeat_lock:
        return int(_heartbeat["count"])


class Handler(BaseHTTPRequestHandler):
    server_version = "WindowsErrorTranslator/1.0"
    protocol_version = "HTTP/1.1"

    # ---------------------------------------------------------- 基础工具
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        if os.environ.get("WET_DEBUG"):
            super().log_message(fmt, *args)

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, text: str, status: int = 200, content_type: str = "text/plain; charset=utf-8") -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return b""
        if length > MAX_BODY:
            raise ValueError("请求体超过 256MB 上限")
        chunks: list[bytes] = []
        remaining = length
        while remaining > 0:
            chunk = self.rfile.read(min(remaining, 1 << 20))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _read_json(self) -> dict[str, Any]:
        raw = self._read_body()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    # ---------------------------------------------------------- 路由
    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if path.startswith("/api/"):
                self._handle_api_get(path, query)
            elif path.startswith("/bg/"):
                self._serve_background(path)
            else:
                self._serve_static(path)
        except BrokenPipeError:
            pass
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        try:
            self._handle_api_post(parsed.path)
        except BrokenPipeError:
            pass
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            match = re.fullmatch(r"/api/history/(\d+)", path)
            if match:
                store.delete_history(int(match.group(1)))
                self._send_json({"ok": True})
                return
            if path == "/api/history":
                store.clear_history()
                self._send_json({"ok": True})
                return
            self._send_json({"ok": False, "error": "未知接口"}, 404)
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)

    def _fail(self, exc: Exception) -> None:
        detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
        if os.environ.get("WET_DEBUG"):
            traceback.print_exc()
        try:
            self._send_json({"ok": False, "error": detail}, 500)
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------- GET
    def _handle_api_get(self, path: str, query: dict[str, list[str]]) -> None:
        if path == "/api/ping":
            from . import APP_NAME, APP_NAME_EN, APP_VERSION, DEVELOPER

            self._send_json(
                {
                    "ok": True,
                    "app": "wet",
                    "name": APP_NAME,
                    "name_en": APP_NAME_EN,
                    "version": APP_VERSION,
                    "developer": DEVELOPER,
                }
            )
            return

        if path == "/api/bootstrap":
            from . import APP_NAME, APP_NAME_EN, APP_VERSION, DEVELOPER

            touch_heartbeat()  # 页面已经连上了
            kb = get_kb()
            current_bg = backgrounds.current()
            self._send_json(
                {
                    "ok": True,
                    "app": {
                        "name": APP_NAME,
                        "name_en": APP_NAME_EN,
                        "version": APP_VERSION,
                        "developer": DEVELOPER,
                    },
                    "settings": store.get_public_settings(),
                    "kb": kb.stats(),
                    "samples": SAMPLES,
                    "store": store.stats(),
                    "background": {
                        "current": {
                            "id": current_bg["id"],
                            "url": current_bg["url"],
                            "name": current_bg["name"],
                            "palette": current_bg.get("palette", {}),
                        }
                        if current_bg
                        else None,
                        "count": len(backgrounds.all_items()),
                    },
                }
            )
            return

        if path == "/api/crashscan":
            from . import crashscan

            analyze = query.get("analyze", ["1"])[0] not in ("0", "false")
            self._send_json({"ok": True, **crashscan.scan(analyze_dumps=analyze)})
            return

        # ------------------------------------------------------ 系统工具
        if path == "/api/sysops/actions":
            try:
                from . import sysops
            except ImportError:
                self._send_json({"ok": False, "error": "系统工具模块缺失（core/sysops.py）"}, 503)
                return
            self._send_json({"ok": True, "actions": sysops.list_actions(), "status": sysops.status()})
            return

        if path == "/api/sysops/status":
            try:
                from . import sysops
            except ImportError:
                self._send_json({"ok": False, "error": "系统工具模块缺失"}, 503)
                return
            self._send_json({"ok": True, "status": sysops.status()})
            return

        if path == "/api/backgrounds":
            items = backgrounds.all_items()
            current_bg = backgrounds.current()
            self._send_json(
                {
                    "ok": True,
                    "items": [
                        {
                            "id": item["id"],
                            "name": item["name"],
                            "url": item["url"],
                            "origin": item["origin"],
                            "size": item.get("size", []),
                            "palette": item.get("palette", {}),
                        }
                        for item in items
                    ],
                    "current": current_bg["id"] if current_bg else "none",
                }
            )
            return

        if path == "/api/system":
            force = query.get("refresh", ["0"])[0] in ("1", "true")
            self._send_json({"ok": True, "system": wininfo.snapshot(force=force)})
            return

        if path == "/api/history":
            limit = int(query.get("limit", ["60"])[0] or 60)
            offset = int(query.get("offset", ["0"])[0] or 0)
            q = query.get("q", [""])[0]
            self._send_json({"ok": True, **store.list_history(limit=limit, offset=offset, query=q)})
            return

        match = re.fullmatch(r"/api/history/(\d+)", path)
        if match:
            item = store.get_history(int(match.group(1)))
            if not item:
                self._send_json({"ok": False, "error": "记录不存在"}, 404)
                return
            self._send_json({"ok": True, "item": item})
            return

        if path == "/api/settings":
            self._send_json({"ok": True, "settings": store.get_public_settings()})
            return

        if path == "/api/entries":
            kb = get_kb()
            q = (query.get("q", [""])[0] or "").strip().lower()
            limit = int(query.get("limit", ["200"])[0] or 200)
            items = []
            for entry in kb.entries:
                haystack = " ".join(
                    [entry["title"], entry["plain"], " ".join(entry["codes"]), " ".join(entry["keywords"])]
                ).lower()
                if q and q not in haystack:
                    continue
                items.append(
                    {
                        "id": entry["id"],
                        "title": entry["title"],
                        "plain": entry["plain"],
                        "severity": entry["severity"],
                        "category": entry["category"],
                        "codes": entry["codes"][:6],
                        "tags": entry["tags"],
                    }
                )
                if len(items) >= limit:
                    break
            self._send_json({"ok": True, "items": items, "total": len(items)})
            return

        match = re.fullmatch(r"/api/entry/([\w\-\.]+)", path)
        if match:
            entry = get_kb().get(match.group(1))
            if not entry:
                self._send_json({"ok": False, "error": "条目不存在"}, 404)
                return
            self._send_json({"ok": True, "entry": entry})
            return

        self._send_json({"ok": False, "error": "未知接口"}, 404)

    # ---------------------------------------------------------- POST
    def _handle_api_post(self, path: str) -> None:
        if path == "/api/heartbeat":
            touch_heartbeat()
            self._read_body()
            self._send_json({"ok": True})
            return

        if path == "/api/analyze":
            body = self._read_json()
            text = str(body.get("text") or "")
            use_ai = bool(body.get("use_ai", True))
            self._do_analyze(text, {}, use_ai, save=True)
            return

        if path == "/api/upload":
            filename = urllib.parse.unquote(self.headers.get("X-Filename") or "uploaded.txt")
            data = self._read_body()
            if not data:
                self._send_json({"ok": False, "error": "文件是空的"}, 400)
                return
            text, meta = extractors.extract_text_from_file(data, filename)
            use_ai = (self.headers.get("X-Use-AI") or "1") != "0"
            self._do_analyze(text, meta, use_ai, save=True)
            return

        if path == "/api/analyze-entry":
            body = self._read_json()
            entry_id = str(body.get("id") or "")
            entry = get_kb().get(entry_id)
            if not entry:
                self._send_json({"ok": False, "error": "条目不存在"}, 404)
                return
            self._do_analyze(entry["title"], {"entry_id": entry_id}, False, save=False)
            return

        if path == "/api/settings":
            body = self._read_json()
            self._send_json({"ok": True, "settings": store.save_settings(body)})
            return

        if path == "/api/ai/test":
            body = self._read_json()
            settings = store.get_settings()
            settings.update({k: v for k, v in body.items() if k in settings})
            self._send_json({"ok": True, "result": ai.test_connection(settings)})
            return

        if path == "/api/export":
            body = self._read_json()
            report = str(body.get("report") or "")
            if not report:
                self._send_json({"ok": False, "error": "没有可导出的内容"}, 400)
                return
            lines = [
                f"# {body.get('title') or 'Windows 错误分析报告'}",
                "",
                f"> 生成时间：{body.get('time') or ''}",
                "",
                report,
            ]
            self._send_json({"ok": True, "markdown": "\n".join(lines)})
            return

        # ------------------------------------------------------ 系统工具
        if path == "/api/sysops/run":
            try:
                from . import sysops
            except ImportError:
                self._send_json({"ok": False, "error": "系统工具模块缺失"}, 503)
                return
            body = self._read_json()
            action_id = str(body.get("action_id") or "")
            params = body.get("params") or {}
            if not action_id:
                self._send_json({"ok": False, "error": "缺少 action_id"}, 400)
                return
            self._send_json({"ok": True, "result": sysops.run(action_id, params)})
            return

        # ------------------------------------------------------ 背景图
        if path == "/api/background/upload":
            filename = urllib.parse.unquote(self.headers.get("X-Filename") or "background.jpg")
            # 调色板由前端 Canvas 算好传来（服务端不依赖图像库）
            known: dict[str, Any] | None = None
            raw_palette = self.headers.get("X-Palette")
            if raw_palette:
                try:
                    known = json.loads(urllib.parse.unquote(raw_palette))
                except json.JSONDecodeError:
                    known = None
            size: list[int] | None = None
            raw_size = self.headers.get("X-Image-Size")
            if raw_size and "x" in raw_size:
                try:
                    width, height = raw_size.split("x", 1)
                    size = [int(width), int(height)]
                except ValueError:
                    size = None

            data = self._read_body()
            if not data:
                self._send_json({"ok": False, "error": "文件是空的"}, 400)
                return
            try:
                item = backgrounds.import_custom(filename, data, known, size)
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, 400)
                return
            store.save_settings({"background_id": item["id"]})
            self._send_json({"ok": True, "item": item})
            return

        if path == "/api/background/remove":
            body = self._read_json()
            item_id = str(body.get("id") or "")
            removed = backgrounds.remove_custom(item_id)
            if removed and store.get_settings().get("background_id") == item_id:
                first = backgrounds.all_items()
                store.save_settings({"background_id": first[0]["id"] if first else "none"})
            self._send_json({"ok": True, "removed": removed})
            return

        self._send_json({"ok": False, "error": "未知接口"}, 404)

    # ---------------------------------------------------------- 分析主流程
    def _do_analyze(self, text: str, meta: dict[str, Any], use_ai: bool, save: bool) -> None:
        if not text.strip():
            self._send_json({"ok": False, "error": "输入是空的，把报错内容粘进来或拖个文件试试"}, 400)
            return

        settings = store.get_settings()
        engine = analyzer.get_analyzer()
        result = engine.analyze(text, meta)
        result["query"] = text[:4000]

        # 本机环境：只在开启时采集，避免每次分析都开一次 PowerShell
        system_info: dict[str, Any] | None = None
        if settings.get("auto_system_info"):
            system_info = wininfo.snapshot()
            result["system"] = {
                "available": system_info.get("available", False),
                "summary": system_info.get("summary", ""),
                "os_caption": system_info.get("os_caption", ""),
                "os_build": system_info.get("os_build", ""),
                "ram_total_gb": system_info.get("ram_total_gb"),
                "system_drive_free_gb": system_info.get("system_drive_free_gb"),
                "gpu": system_info.get("gpu", ""),
                "minidumps": system_info.get("minidumps", 0),
            }

        # AI 增强（可选、可失败）
        ai_outcome = {"used": False, "text": "", "model": "", "error": ""}
        if use_ai and settings.get("ai_enabled"):
            ai_outcome = ai.enrich(result, settings, system_info)
            result["ai"] = ai_outcome
            if ai_outcome.get("used"):
                result["engine"] = "offline+ai"
                result["report_markdown"] = analyzer.to_markdown(result, result.get("system"))
        else:
            result["ai"] = {"used": False, "text": "", "model": "", "error": ""}

        if save:
            try:
                result["history_id"] = store.add_history(result, text)
            except Exception as exc:  # noqa: BLE001 - 存不下历史也不能让分析失败
                result["history_id"] = None
                result["history_error"] = str(exc)

        self._send_json(result)

    # ---------------------------------------------------------- 静态资源
    def _serve_background(self, path: str) -> None:
        """背景图单独一条路由：内置的走 ui/backgrounds，自定义的走数据目录。"""
        match = re.fullmatch(r"/bg/(builtin|custom)/([\w\-\.]+)", path)
        if not match:
            self._send_text("404 Not Found", 404)
            return
        kind, filename = match.group(1), match.group(2)
        base = backgrounds.BUILTIN_DIR if kind == "builtin" else backgrounds.custom_dir()
        target = (base / filename).resolve()
        try:
            target.relative_to(base.resolve())
        except ValueError:
            self._send_text("403 Forbidden", 403)
            return
        if not target.exists() or not target.is_file():
            self._send_text("404 Not Found", 404)
            return
        suffix = target.suffix.lower()
        content_type = _MIME_OVERRIDES.get(suffix) or mimetypes.guess_type(str(target))[0] or "image/jpeg"
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=86400")
        self.end_headers()
        self.wfile.write(data)

    def _serve_static(self, path: str) -> None:
        rel = path.lstrip("/") or "index.html"
        if rel in ("", "/"):
            rel = "index.html"
        target = (UI_DIR / rel).resolve()
        try:
            target.relative_to(UI_DIR.resolve())
        except ValueError:
            self._send_text("403 Forbidden", 403)
            return
        if not target.exists() or not target.is_file():
            # 单页应用回退
            target = UI_DIR / "index.html"
            if not target.exists():
                self._send_text("UI 资源缺失", 500)
                return
        suffix = target.suffix.lower()
        content_type = _MIME_OVERRIDES.get(suffix) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache" if suffix != ".html" else "no-store")
        self.end_headers()
        self.wfile.write(data)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address) -> None:  # noqa: ANN001
        """浏览器关窗口/刷新会直接掐断连接，这不是故障，别往日志里刷堆栈。"""
        import sys as _sys

        exc = _sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def create(host: str = "127.0.0.1", port: int = 0) -> Server:
    return Server((host, port), Handler)


def serve_in_thread(host: str = "127.0.0.1", port: int = 0) -> tuple[Server, threading.Thread]:
    httpd = create(host, port)
    thread = threading.Thread(target=httpd.serve_forever, name="wet-http", daemon=True)
    thread.start()
    return httpd, thread


__all__ = ["create", "serve_in_thread", "Handler", "SAMPLES"]
