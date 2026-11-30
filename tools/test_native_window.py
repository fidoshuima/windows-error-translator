"""验证原生窗口（pywebview + WebView2）能否正确承载界面。

作者: fidoshuima

这台机器上 Edge 的 --app 模式表现不稳定（有时窗口空白、有时要管理员权限）。
本脚本用 pywebview 开一个**自己的原生窗口**，内嵌系统 WebView2，
然后读取页面里的实际状态来证明它真的渲染了，而不是只看进程有没有起来。
"""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PORT = 47988


def wait_server(timeout: float = 30.0) -> bool:
    started = time.time()
    while time.time() - started < timeout:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/ping", timeout=2) as resp:
                if json.loads(resp.read().decode()).get("app") == "wet":
                    return True
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    return False


def main() -> int:
    from core import server

    httpd, _thread = server.serve_in_thread("127.0.0.1", PORT)
    url = f"http://127.0.0.1:{PORT}/"
    if not wait_server(20):
        print("FAIL 服务没起来")
        return 1
    print(f"服务就绪: {url}")

    import webview

    print("pywebview 已导入，准备创建窗口…")
    window = webview.create_window(
        "验证窗口",
        url,
        width=1280,
        height=900,
        background_color="#131314",
    )
    result: dict = {}

    def on_loaded() -> None:
        # 等前端 boot() 跑完（它会 fetch /api/bootstrap 并渲染）
        time.sleep(4.0)
        try:
            result["title"] = window.evaluate_js("document.title")
            result["theme"] = window.evaluate_js("document.documentElement.dataset.theme")
            result["perf"] = window.evaluate_js("document.documentElement.dataset.perf")
            result["views"] = window.evaluate_js("document.querySelectorAll('.view').length")
            result["navItems"] = window.evaluate_js("document.querySelectorAll('.nav-item').length")
            result["hero"] = window.evaluate_js("(document.querySelector('#hero-kb')||{}).textContent")
            result["lensOk"] = window.evaluate_js("!!window.WetLens")
            result["bgLoaded"] = window.evaluate_js(
                "!!(getComputedStyle(document.querySelector('#bg-photo')).backgroundImage||'').includes('url')"
            )
            result["bodyText"] = window.evaluate_js(
                "document.body.innerText.replace(/\\s+/g,' ').slice(0,60)"
            )
        except Exception as exc:  # noqa: BLE001
            result["error"] = str(exc)
        finally:
            window.destroy()

    window.events.loaded += on_loaded

    try:
        webview.start(debug=False)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL 窗口启动失败: {exc}")
        httpd.shutdown()
        return 2

    try:
        httpd.shutdown()
    except Exception:  # noqa: BLE001
        pass

    print("\n=== 窗口内实测 ===")
    for key in ("title", "theme", "perf", "views", "navItems", "hero", "lensOk", "bgLoaded", "bodyText", "error"):
        if key in result:
            print(f"  {key}: {result[key]}")

    ok = (
        result.get("views", 0) >= 6
        and result.get("navItems", 0) >= 5
        and result.get("lensOk") is True
        and result.get("bgLoaded") is True
        and "error" not in result
    )
    print("\n结果:", "PASS 原生窗口渲染正常" if ok else "FAIL 渲染不完整")
    return 0 if ok else 3


if __name__ == "__main__":
    raise SystemExit(main())
