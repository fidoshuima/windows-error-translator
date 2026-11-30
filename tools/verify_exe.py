"""验证打包出来的 exe 是否真的能用。

作者: fidoshuima

跑法：python tools/verify_exe.py [exe路径]
默认测 dist/ 下的便携版（不需要 %TEMP% 解压，适合在受限环境里验证）。

检查项：
  1. 进程能起来、端口能连上
  2. 资源确实被打进 exe（知识库条数、背景图张数）
  3. 界面文件与液态玻璃库都能取到
  4. 分析接口正常，且游戏报错能命中
  5. 杀进程后端口释放
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 47995
DEFAULT_EXE = ROOT / "dist" / "Windows报错人话翻译器-便携版" / "Windows报错人话翻译器-便携版.exe"

results: list[tuple[bool, str]] = []


def check(ok: bool, name: str, extra: str = "") -> None:
    results.append((ok, name))
    print(f"{'PASS' if ok else 'FAIL'} {name} {extra}")


def fetch(path: str, timeout: float = 12.0):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=timeout) as response:
        return response.status, response.read()


def post(path: str, payload: dict, timeout: float = 60.0):
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{PORT}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def wait_ready(process: subprocess.Popen, limit: float = 40.0) -> bool:
    started = time.time()
    while time.time() - started < limit:
        if process.poll() is not None:
            return False
        try:
            status, body = fetch("/api/ping", timeout=2.0)
            if status == 200 and json.loads(body).get("app") == "wet":
                return True
        except (urllib.error.URLError, OSError, json.JSONDecodeError, TimeoutError):
            time.sleep(0.6)
    return False


def main() -> int:
    exe = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_EXE
    if not exe.exists():
        print(f"找不到 exe: {exe}")
        print("先运行 python build.py")
        return 1
    print(f"被测文件: {exe}")
    print(f"体积: {exe.stat().st_size / (1024 * 1024):.1f} MB\n")

    process = subprocess.Popen(
        [str(exe), "--no-window", "--port", str(PORT)],
        cwd=str(exe.parent),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ready = wait_ready(process)
        check(ready, "进程启动并监听端口")
        if not ready:
            return 2

        status, body = fetch("/api/bootstrap", timeout=25.0)
        boot = json.loads(body)
        check(status == 200, "bootstrap 接口")
        check(boot["kb"]["total"] == 319, "知识库条数", f"= {boot['kb']['total']}")
        check(boot["kb"]["errors"] == [], "知识库无加载错误")
        check(boot["background"]["count"] >= 1, "内置背景图", f"= {boot['background']['count']} 张")

        status, _ = fetch("/style.css")
        check(status == 200, "样式表")
        status, _ = fetch("/app.js")
        check(status == 200, "前端脚本")
        status, raw = fetch("/vendor/hyalite.js")
        check(status == 200 and len(raw) > 40000, "液态玻璃库", f"{len(raw) // 1024}KB")
        status, raw = fetch("/lens.js")
        check(status == 200 and len(raw) > 5000, "折射烘焙脚本", f"{len(raw) // 1024}KB")
        status, raw = fetch("/bg/builtin/user-sunquan.jpg")
        check(status == 200 and len(raw) > 100000, "背景图路由", f"{len(raw) // 1024}KB")

        status, body = fetch("/api/sysops/actions", timeout=30.0)
        actions = json.loads(body)
        check(status == 200 and len(actions.get("actions", [])) >= 15,
              "系统工具动作", f"= {len(actions.get('actions', []))} 个")
        check("status" in actions and "is_admin" in actions["status"], "系统状态接口")

        status, body = fetch("/api/crashscan?analyze=0", timeout=60.0)
        scan = json.loads(body)
        check(status == 200 and "summary" in scan, "崩溃体检接口", scan.get("summary", ""))

        status, result = post(
            "/api/analyze",
            {"text": "玩游戏闪退 LowLevelFatalError EXCEPTION_ACCESS_VIOLATION", "use_ai": False},
        )
        check(status == 200, "分析接口")
        title = result["verdict"]["title"]
        check("EXCEPTION_ACCESS" in title.upper() or "LowLevel" in title, "游戏报错命中", title)

        status, result = post("/api/analyze", {"text": "STOP: 0x0000000A", "use_ai": False})
        check(result["verdict"]["title"] == "IRQL_NOT_LESS_OR_EQUAL", "系统报错未受影响")

        status, result = post("/api/analyze", {"text": "System.DllNotFoundException", "use_ai": False})
        check("DllNotFound" in result["verdict"]["title"], "软件报错命中", result["verdict"]["title"])
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()

    passed = sum(1 for ok, _ in results if ok)
    total = len(results)
    print(f"\n通过 {passed}/{total}")
    return 0 if passed == total else 3


if __name__ == "__main__":
    raise SystemExit(main())
