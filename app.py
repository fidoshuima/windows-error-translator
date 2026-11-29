"""Windows报错人话翻译器 —— 启动器。

作者: fidoshuima
许可: MIT

启动流程
--------
1. 在本机回环地址起一个 HTTP 服务（只监听 127.0.0.1，外部访问不到）；
2. 用 Edge / Chrome 的 `--app` 模式打开它 —— 没有地址栏、没有标签页，
   看起来就是一个正常的桌面软件窗口，而且用的是系统自带的 WebView2 内核；
3. 关掉窗口就等于退出，后台服务随之结束。

这么做的好处：不需要 Electron 那 150MB 运行时，不需要 .NET，不需要管理员权限，
Python 装好就能跑；界面又能用现代 Web 技术做到圆角、毛玻璃、动效。
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import APP_NAME, APP_VERSION, DEVELOPER, server, store  # noqa: E402

PREFERRED_PORT = 47821
WINDOW_SIZE = "1280,900"

BROWSER_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]

_STREAM_LOG: Path | None = None


def redirect_streams() -> None:
    """pythonw.exe 下 sys.stdout / sys.stderr 是 None。

    这是用 pythonw 启动 GUI 程序最容易踩的坑：任何一句 print() 都会抛
    AttributeError: 'NoneType' object has no attribute 'write'，
    而进程没有任何窗口、没有任何输出，用户看到的现象是"双击了，没反应"。

    这里把它们重定向到日志文件，既救活 print，又留下排错线索。
    """
    global _STREAM_LOG
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        target: Path = store.app_dir() / "runtime.log"
    except Exception:  # noqa: BLE001
        target = Path(os.devnull)
    _STREAM_LOG = target
    try:
        # 单次运行不超过 2MB，避免日志无限膨胀
        if target.exists() and target.stat().st_size > 2 * 1024 * 1024:
            target.write_text("", encoding="utf-8")
        handle = open(target, "a", encoding="utf-8", buffering=1, errors="replace")
    except OSError:
        handle = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = handle
    if sys.stderr is None:
        sys.stderr = handle


def show_fatal(message: str) -> None:
    """无控制台时用消息框把错误摆到用户面前，同时写日志。

    设置环境变量 WET_NO_DIALOG=1 可跳过弹窗（自动化测试用，
    否则一个没人点的消息框会把进程和调用方一起挂住）。
    """
    try:
        if _STREAM_LOG:
            with open(_STREAM_LOG, "a", encoding="utf-8", errors="replace") as fh:
                fh.write("\n===== 启动失败 =====\n" + message + "\n")
    except OSError:
        pass
    if os.environ.get("WET_NO_DIALOG") == "1":
        print(message, file=sys.stderr)
        return
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None,
            f"{APP_NAME} 启动失败。\n\n{message[:900]}\n\n"
            f"详细日志：{_STREAM_LOG or store.app_dir() / 'runtime.log'}",
            f"{APP_NAME} v{APP_VERSION}",
            0x10,  # MB_ICONERROR
        )
    except Exception:  # noqa: BLE001
        print(message, file=sys.stderr)



def find_browser() -> str | None:
    for candidate in BROWSER_CANDIDATES:
        if candidate and Path(candidate).exists():
            return candidate
    return None


def ping(port: int, timeout: float = 0.6) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
            return data if data.get("app") == "wet" else None
    except (urllib.error.URLError, OSError, json.JSONDecodeError, ValueError):
        return None


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def open_window(url: str, browser: str | None) -> subprocess.Popen | None:
    """用 --app 模式开一个无地址栏窗口；失败则退回默认浏览器。"""
    profile_dir = store.app_dir() / "window-profile"
    profile_dir.mkdir(parents=True, exist_ok=True)

    if browser:
        args = [
            browser,
            f"--app={url}",
            f"--window-size={WINDOW_SIZE}",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=msEdgeSidebarV2,msEdgeIdentitySignedOut",
            "--disable-sync",
            "--no-service-autorun",
        ]
        try:
            return subprocess.Popen(args, close_fds=True)
        except OSError:
            pass

    webbrowser.open(url)
    return None


def build_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/"


def watch_window(httpd, grace: float = 90.0, idle_limit: float = 30.0) -> None:
    """窗口关掉就退出。

    不用浏览器进程的句柄判活：Edge 的 --app 进程经常把请求转给已有实例后立刻退出，
    进程没了但窗口还在，用 poll() 会导致「窗口一开，后台就自杀」。

    改由页面发心跳：页面在 → 心跳在；窗口关 → 心跳停 30 秒 → 服务退出。
    宽限期 grace 秒内不判定，留给页面加载。
    """
    started = time.time()
    while True:
        time.sleep(3)
        if time.time() - started < grace:
            continue
        if server.seconds_since_heartbeat() > idle_limit:
            print("页面已关闭，正在退出…")
            try:
                httpd.shutdown()
            except Exception:  # noqa: BLE001
                pass
            return


def main(argv: list[str] | None = None) -> int:
    redirect_streams()
    parser = argparse.ArgumentParser(description=f"{APP_NAME} v{APP_VERSION} by {DEVELOPER}")
    parser.add_argument("--port", type=int, default=0, help="指定端口（默认自动选择）")
    parser.add_argument("--no-window", action="store_true", help="只启动服务，不打开窗口")
    parser.add_argument("--browser", action="store_true", help="强制用普通浏览器打开")
    parser.add_argument("--debug", action="store_true", help="打开调试日志")
    args = parser.parse_args(argv)

    if args.debug:
        os.environ["WET_DEBUG"] = "1"

    # 便于自动化测试与调试：放宽/收紧判活窗口
    grace = float(os.environ.get("WET_GRACE", "90") or 90)
    idle_limit = float(os.environ.get("WET_IDLE_LIMIT", "30") or 30)

    # ---- 已有实例：直接把窗口叫回来
    for candidate in (args.port, PREFERRED_PORT):
        if candidate and ping(candidate):
            url = build_url(candidate)
            print(f"{APP_NAME} 已在运行: {url}")
            if not args.no_window:
                open_window(url, None if args.browser else find_browser())
                time.sleep(0.6)
            return 0

    # ---- 选端口
    port = 0
    if args.port:
        port = args.port
    elif port_free(PREFERRED_PORT):
        port = PREFERRED_PORT

    httpd, _thread = server.serve_in_thread("127.0.0.1", port)
    port = httpd.server_address[1]
    url = build_url(port)

    print("=" * 62)
    print(f"  {APP_NAME}  v{APP_VERSION}")
    print(f"  开发者: {DEVELOPER}   ·   许可: MIT")
    print("=" * 62)
    print(f"  服务地址: {url}")
    print(f"  数据目录: {store.app_dir()}")
    print("  关掉程序窗口即可退出；也可以按 Ctrl+C 结束。")
    print("=" * 62)

    if args.no_window:
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\n已退出。")
        finally:
            httpd.shutdown()
        return 0

    browser = None if args.browser else find_browser()
    proc = open_window(url, browser)
    if proc is None:
        print("  未能拉起内置窗口，已用系统默认浏览器打开。")
        print("  如果浏览器没弹出来，手动访问上面的地址即可。")

    # 用页面心跳判活，而不是靠浏览器进程句柄
    threading.Thread(
        target=watch_window, args=(httpd,), kwargs={"grace": grace, "idle_limit": idle_limit}, daemon=True
    ).start()

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n正在退出…")
    finally:
        try:
            httpd.shutdown()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 - 最后一层兜底，不能静默死去
        import traceback

        redirect_streams()
        detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        try:
            print(detail, file=sys.stderr)
        except Exception:  # noqa: BLE001
            pass
        show_fatal(f"{type(exc).__name__}: {exc}")
        raise SystemExit(1)
