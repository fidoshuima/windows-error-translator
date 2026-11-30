"""构建安装器 exe。

作者: fidoshuima

流程：
  1. 确保便携版已构建（没有就先跑 build.py）
  2. 把便携版目录打成 payload.zip
  3. 用 PyInstaller 把 installer/setup.py + payload.zip 打成一个 Setup.exe

产物：dist/WindowsErrorTranslator-Setup.exe

为什么用便携版做负载
--------------------
单文件版启动要先解压到 %TEMP%，那个目录被限制时会失败（实测踩过）。
安装器直接铺开成目录，启动零解压，也就不挑环境了。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
PORTABLE = DIST / "WindowsErrorTranslator-Portable"
SETUP_NAME = "WindowsErrorTranslator-Setup"


def ensure_portable() -> Path:
    """确保便携版存在且完整。"""
    exe = PORTABLE / "WindowsErrorTranslator-Portable.exe"
    if exe.exists():
        print(f"复用已有便携版（{time.strftime('%H:%M', time.localtime(exe.stat().st_mtime))}）")
        return PORTABLE

    print("没有找到便携版，先构建…")
    result = subprocess.run([sys.executable, str(ROOT / "build.py")], cwd=str(ROOT))
    if result.returncode != 0 or not exe.exists():
        raise SystemExit("便携版构建失败，无法继续")
    return PORTABLE


def make_payload(src: Path) -> Path:
    BUILD.mkdir(parents=True, exist_ok=True)
    payload = BUILD / "payload.zip"
    if payload.exists():
        payload.unlink()

    # 顺便生成图标，供快捷方式用
    icon = src / "app.ico"
    if not icon.exists():
        root_icon = ROOT / "ui" / "favicon.ico"
        if root_icon.exists():
            shutil.copy2(root_icon, icon)

    print("打包安装负载…")
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(src.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(src).as_posix())
    size_mb = payload.stat().st_size / (1024 * 1024)
    print(f"payload.zip: {size_mb:.1f} MB")
    return payload


def build_setup() -> int:
    payload = make_payload(PORTABLE)
    if payload.stat().st_size == 0:
        raise SystemExit("payload 为空")

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        f"--name={SETUP_NAME}",
        f"--icon={ROOT / 'ui' / 'favicon.ico'}",
        f"--distpath={DIST}",
        f"--workpath={BUILD / 'setup_build'}",
        f"--specpath={BUILD}",
        f"--add-data={payload};.",
        "--hidden-import=tkinter",
        "--collect-all=tkinter",
        "--exclude-module=numpy",
        "--exclude-module=pandas",
        "--exclude-module=PIL",
        str(ROOT / "installer" / "setup.py"),
    ]
    print("构建 Setup.exe…")
    result = subprocess.run(cmd, cwd=str(ROOT))
    return result.returncode


def report() -> int:
    exe = DIST / f"{SETUP_NAME}.exe"
    if not exe.exists():
        print("构建失败：没有生成 Setup.exe")
        return 1
    print("\n" + "=" * 60)
    print(f"  安装器：{exe}")
    print(f"  体积：{exe.stat().st_size / (1024 * 1024):.1f} MB")
    print("=" * 60)
    print("  双击安装，会在开始菜单和控制面板注册卸载入口。")
    print("  命令行静默安装：Setup.exe --silent --dir D:\\Apps\\WindowsErrorTranslator")
    return 0


if __name__ == "__main__":
    ensure_portable()
    code = build_setup()
    raise SystemExit(code if code else report())
