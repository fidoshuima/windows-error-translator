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
import tempfile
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
_PROFILE_DIR: Path | None = None


class _Tee:
    """同时写到文件（和原有输出）。

    为什么需要：打包成 windowed exe 后，stdout 有时是 None、有时是个块缓冲的管道，
    结果就是"程序有输出但看不到"——用户报问题、我排查，都拿不到线索。
    改成无论如何都往 runtime.log 写一份，并且每条立刻 flush。
    """

    def __init__(self, *streams) -> None:
        self._streams = [s for s in streams if s is not None]

    def write(self, data: str) -> int:
        for stream in self._streams:
            try:
                stream.write(data)
                stream.flush()
            except Exception:  # noqa: BLE001
                pass
        return len(data)

    def flush(self) -> None:
        for stream in self._streams:
            try:
                stream.flush()
            except Exception:  # noqa: BLE001
                pass

    def isatty(self) -> bool:
        return False


def redirect_streams() -> None:
    """把 stdout/stderr 同时写进日志文件，保证任何启动方式都有日志可查。"""
    global _STREAM_LOG
    if _STREAM_LOG is not None:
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

    sys.stdout = _Tee(sys.stdout, handle)
    sys.stderr = _Tee(sys.stderr, handle)
    print(f"\n===== 启动 {time.strftime('%Y-%m-%d %H:%M:%S')} =====")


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


def _non_ascii_path() -> bool:
    """程序所在路径是否含非 ASCII 字符。

    实测：pythonnet 的 .NET 加载器解析不了含中文的路径，
    结果是原生窗口起不来、回落浏览器。所以启动时明确提示。
    """
    try:
        target = sys.executable if getattr(sys, "frozen", False) else str(ROOT)
        target.encode("ascii")
        return False
    except (UnicodeEncodeError, TypeError):
        return True


def is_admin() -> bool:
    """当前进程是否提权。只用来写日志，程序本身不需要管理员权限。"""
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def _writable(path: Path) -> bool:
    """真的写一个文件试试，别只靠 os.access（ACL 场景下它会骗人）。"""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".wet_write_test_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def pick_profile_dir() -> Path | None:
    """挑一个当前用户**真的能写**的浏览器配置目录。

    为什么需要这个：如果之前用管理员权限运行过一次，Edge 会把 window-profile
    写成一堆管理员独占的文件；之后再以普通权限启动，Edge 打不开这个 profile，
    于是窗口根本出不来——用户看到的就是"不用管理员权限就打不开"。

    这里按顺序试几个位置，第一个能写的就用。
    """
    candidates = [
        store.app_dir() / "window-profile",
        store.app_dir() / "window-profile-2",
        Path(tempfile.gettempdir()) / "WindowsErrorTranslator" / "window-profile",
    ]
    for candidate in candidates:
        if _writable(candidate):
            return candidate
    return None


def clean_stale_locks(profile_dir: Path) -> None:
    """清掉上次浏览器被强杀留下的 Singleton 锁。

    Chromium 系浏览器会在 profile 里放 SingletonLock / SingletonCookie /
    SingletonSocket。如果上次进程是被任务管理器或崩溃结束的，这些锁会留下，
    下次用同一个 profile 启动就会直接退出——表现同样是"双击没窗口"。
    """
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"):
        target = profile_dir / name
        try:
            if target.exists() or target.is_symlink():
                target.unlink()
                print(f"已清理残留锁: {name}")
        except OSError:
            pass


def show_splash_until_connected(timeout: float = 90.0) -> None:
    """在页面加载期间显示一个提示窗。

    为什么需要：`--app` 模式用全新 profile 冷启动时，浏览器要先初始化配置目录，
    在低配机器上要 20-40 秒，这段时间窗口是**空白**的。
    用户会以为"打不开"。这里先弹一个"正在启动"的小窗，等页面发出第一次心跳就自动关掉。
    """
    try:
        import tkinter as tk
    except ImportError:
        return

    try:
        root = tk.Tk()
    except Exception:  # noqa: BLE001
        return

    root.title(APP_NAME)
    root.geometry("440x170")
    root.configure(bg="#131315")
    root.resizable(False, False)
    try:
        root.attributes("-topmost", True)
    except Exception:  # noqa: BLE001
        pass

    tk.Label(root, text=APP_NAME, bg="#131315", fg="#ECEEF6",
             font=("Microsoft YaHei UI", 13, "bold")).pack(pady=(28, 6))
    tip = tk.Label(root, text="正在启动界面…", bg="#131315", fg="#A3A8BE",
                   font=("Microsoft YaHei UI", 10))
    tip.pack()
    detail = tk.Label(root, text="首次启动要初始化浏览器配置，可能需要 20-40 秒",
                      bg="#131315", fg="#6C7189", font=("Microsoft YaHei UI", 9))
    detail.pack(pady=(4, 0))

    deadline = time.time() + timeout

    def poll() -> None:
        if server.heartbeat_count() > 0:
            root.destroy()
            return
        left = deadline - time.time()
        if left <= 0:
            tip.configure(text="界面还没连上，已尝试用默认浏览器打开")
            root.after(1500, root.destroy)
            return
        tip.configure(text=f"正在启动界面…（已等 {int(timeout - left)} 秒）")
        root.after(400, poll)

    root.after(400, poll)
    try:
        root.mainloop()
    except Exception:  # noqa: BLE001
        pass


def open_window(url: str, browser: str | None) -> subprocess.Popen | None:
    """用 --app 模式开一个无地址栏窗口；失败则退回默认浏览器。

    关键改动：**每次启动都用全新的临时 profile**。

    之前复用固定目录，踩了两个坑：
      · 提权运行过一次后，目录变成管理员独占，普通权限再也打不开（窗口空白）；
      · 浏览器被强杀会留下 SingletonLock，下次直接起不来。
    临时目录用完即删，这两个问题都不存在了。
    """
    global _PROFILE_DIR
    profile_dir = Path(tempfile.mkdtemp(prefix="wet-profile-"))
    _PROFILE_DIR = profile_dir
    print(f"窗口配置目录（临时）: {profile_dir}")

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
            proc = subprocess.Popen(args, close_fds=True)
            print(f"已启动内置窗口: {browser} (PID {proc.pid})")
            return proc
        except OSError as exc:
            print(f"内置窗口启动失败: {exc}，改用默认浏览器")
    else:
        print("没有找到 Edge/Chrome，改用默认浏览器")

    webbrowser.open(url)
    print(f"已用默认浏览器打开: {url}")
    return None


def cleanup_profile() -> None:
    """退出时删掉临时 profile，别在 Temp 里留垃圾。"""
    if _PROFILE_DIR is None:
        return
    import shutil
    try:
        shutil.rmtree(_PROFILE_DIR, ignore_errors=True)
    except Exception:  # noqa: BLE001
        pass


def build_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/"


def watch_window(httpd, stop_event, grace: float = 90.0, idle_limit: float = 30.0) -> None:
    """窗口关掉就退出——但绝不在"界面从没连上"的情况下自杀。

    这里有一条踩过的坑，代价是发布后第一次双击就是"什么都没发生"：
    原来只要「一段时间没收到心跳」就退出。而打包后的 exe 里，Edge 的 --app 窗口
    可能因为已有实例、profile 被占、策略拦截等原因没接管，页面根本没加载，
    自然没有心跳。于是后台服务在 2 分钟后把自己关掉，用户看到的就是
    "双击 exe，窗口没出来"。

    现在改成两段式：
      · **从没收到过心跳** → 永不自杀。服务一直挂着，用户随时可手动打开地址。
      · 收到过心跳后又停了 → 窗口确实被关了，正常退出。

    另外，20 秒还没动静就用默认浏览器兜底打开一次，把"没反应"变成"至少有个页面"。

    注意：这里**不直接调 httpd.shutdown()**。从非服务线程调它会在某些时序下卡住
    （实测 join 10 秒都退不出来）。改成只置一个 Event，由主线程去关服务。
    """
    started = time.time()
    seen_heartbeat = False
    fallback_done = False
    try:
        url = build_url(httpd.server_address[1])
    except Exception:  # noqa: BLE001
        url = "http://127.0.0.1:47821/"
    last_hint = 0.0

    while not stop_event.is_set():
        time.sleep(2)
        if stop_event.is_set():
            return
        idle = server.seconds_since_heartbeat()
        elapsed = time.time() - started

        # 用计数器而不是采样时间：只要页面发过任何一次心跳，就算"连上过"
        if not seen_heartbeat and server.heartbeat_count() > 0:
            seen_heartbeat = True

        if not seen_heartbeat:
            if not fallback_done and elapsed > 12:
                fallback_done = True
                print(f"内置窗口没有连上，改用默认浏览器打开: {url}")
                try:
                    webbrowser.open(url)
                except Exception as exc:  # noqa: BLE001
                    print(f"默认浏览器也打不开: {exc}")
            if elapsed - last_hint > 60:
                last_hint = elapsed
                print(f"等待界面连接中…（也可以在浏览器里手动打开 {url}）")
            continue

        if elapsed < grace:
            continue
        if idle > idle_limit:
            print("页面已关闭，正在退出…")
            stop_event.set()
            return


def main(argv: list[str] | None = None) -> int:
    redirect_streams()
    parser = argparse.ArgumentParser(description=f"{APP_NAME} v{APP_VERSION} by {DEVELOPER}")
    parser.add_argument("--port", type=int, default=0, help="指定端口（默认自动选择）")
    parser.add_argument("--no-window", action="store_true", help="只启动服务，不打开窗口")
    parser.add_argument("--browser", action="store_true", help="强制用普通浏览器打开")
    parser.add_argument("--install", action="store_true", help="安装到本机（复制文件、建快捷方式、注册卸载项）")
    parser.add_argument("--uninstall", action="store_true", help="卸载")
    parser.add_argument("--dir", default="", help="配合 --install 指定安装目录")
    parser.add_argument("--no-desktop", action="store_true", help="不创建桌面快捷方式")
    parser.add_argument("--remove-data", action="store_true", help="卸载时同时删除用户数据")
    parser.add_argument("--ui", choices=("native", "web"), default="web",
                        help="界面类型：native=原生窗口（默认，不启动浏览器）；web=浏览器界面")
    parser.add_argument("--app-window", action="store_true",
                        help="用 Edge/Chrome 的 --app 模式开无地址栏窗口（部分机器会空白，慎用）")
    parser.add_argument("--debug", action="store_true", help="打开调试日志")
    args = parser.parse_args(argv)

    if args.debug:
        os.environ["WET_DEBUG"] = "1"

    # ---- 安装 / 卸载：纯命令行完成，不启动服务也不需要界面
    if args.install or args.uninstall:
        from core import installer
        if args.uninstall:
            ok, detail = installer.uninstall(args.remove_data)
        else:
            target = Path(args.dir) if args.dir else None
            ok, detail = installer.install(target, desktop=not args.no_desktop)
        print(detail)
        return 0 if ok else 1

    # 原生界面直接调 core，不需要起 HTTP 服务，也不用任何浏览器
    if args.ui == "native":
        print("=" * 62)
        print(f"  {APP_NAME}  v{APP_VERSION}")
        print(f"  开发者: {DEVELOPER}   ·   许可: MIT")
        print(f"  界面: 原生窗口（Tkinter），不启动浏览器")
        print(f"  数据目录: {store.app_dir()}")
        print("=" * 62)
        from native import App
        try:
            App().run()
        except Exception as exc:  # noqa: BLE001
            import traceback
            detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
            print(f"界面启动失败: {detail}")
            show_fatal(f"界面启动失败：{detail}")
            return 1
        return 0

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
    print(f"  管理员权限: {'是' if is_admin() else '否（本程序不需要，出现异常时可据此判断）'}")
    print(f"  程序路径: {sys.executable}")
    if _non_ascii_path():
        print("  ⚠ 程序路径含非 ASCII 字符（中文等），原生窗口可能无法启动。")
        print("    建议把整个文件夹移到纯英文路径下，例如 C:\\Apps\\WindowsErrorTranslator")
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

    # 默认用系统默认浏览器打开：这是唯一在所有机器上都可靠的方式。
    # Edge 的 --app 窗口在部分机器上会"窗口出来了但页面空白"（profile 被挡、策略拦截等），
    # 想要无地址栏窗口时加 --app-window 自己承担风险。
    if args.app_window:
        # 无地址栏窗口：每次用全新临时 profile，避开"窗口开了但页面空白"
        proc = open_window(url, None if args.browser else find_browser())
        if proc is not None:
            print("  已用 --app 模式打开无地址栏窗口。")
            # 等页面连上（期间显示提示窗，避免用户以为打不开）
            show_splash_until_connected()
        else:
            print("  已改用默认浏览器打开。")
    else:
        # 默认：系统默认浏览器。这是唯一在所有机器上都能保证渲染出来的方式
        # （--app 窗口在部分机器上会因为 profile / 策略问题显示空白页）。
        webbrowser.open(url)
        print(f"  已用默认浏览器打开: {url}")

    # 用页面心跳判活，而不是靠浏览器进程句柄。
    # 看门狗只负责置位 stop_event，关服务由主线程做（跨线程 shutdown 会卡住）。
    stop_event = threading.Event()
    threading.Thread(
        target=watch_window,
        args=(httpd, stop_event),
        kwargs={"grace": grace, "idle_limit": idle_limit},
        daemon=True,
    ).start()

    try:
        while not stop_event.wait(0.5):
            pass
    except KeyboardInterrupt:
        print("\n正在退出…")
    finally:
        cleanup_profile()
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
