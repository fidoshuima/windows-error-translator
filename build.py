"""一键打包成 Windows exe。

作者: fidoshuima

用法（项目根目录，需要先 pip install pyinstaller）：

    python build.py              # 干净重建
    python build.py --fast       # 跳过清理，增量重建

产物：
    dist/Windows报错人话翻译器.exe

为什么是单文件
--------------
用户下载一个 exe 双击就能用，不用管目录结构、不用装 Python。
代价是每次启动要把内置资源解压到 %TEMP%，大约 1-2 秒——对这个体量可以接受。

为什么不用 UPX 压缩
------------------
UPX 压过的 exe 被杀软误报的概率明显上升。这个软件本来就是给"电脑出问题的人"用的，
被当成病毒拦下来是最糟的体验，所以宁可不省那几 MB。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_NAME = "Windows报错人话翻译器"
# 产物文件名必须是纯 ASCII：pythonnet 的 .NET 加载器解析不了含中文的程序路径，
# 会导致原生窗口起不来（实测：中文路径 100% 失败，改成英文就正常）。
EXE_STEM = "WindowsErrorTranslator"
DIST = ROOT / "dist"
BUILD = ROOT / "build"


def name_suffix() -> str:
    """支持 --suffix=xxx，用来避开被占用的旧文件名。"""
    for arg in sys.argv[1:]:
        if arg.startswith("--suffix="):
            return arg.split("=", 1)[1]
    return ""


def check_pyinstaller() -> bool:
    try:
        import PyInstaller  # noqa: F401

        return True
    except ImportError:
        print("没有找到 PyInstaller。先执行：")
        print("    python -m pip install pyinstaller")
        return False


def clean() -> None:
    for path in (BUILD, DIST):
        if path.exists():
            print(f"清理 {path.name}/")
            shutil.rmtree(path, ignore_errors=True)
    spec = ROOT / f"{APP_NAME}.spec"
    if spec.exists():
        spec.unlink()


def build(mode: str = "onefile") -> int:
    # --add-data 的格式是 "源;目标"，Windows 用分号。
    # ui 整个目录一起打，避免以后新增前端文件忘了加（lens.js 就漏过一次）。
    add_data = [
        (ROOT / "data", "data"),
        (ROOT / "ui", "ui"),
        (ROOT / "README.md", "."),
        (ROOT / "LICENSE", "."),
        (ROOT / "NOTICE.md", "."),
    ]

    suffix = name_suffix()
    base_name = f"{EXE_STEM}{suffix}"
    name = base_name if mode == "onefile" else f"{base_name}-Portable"
    cmd: list[str] = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        f"--name={name}",
        f"--icon={ROOT / 'ui' / 'favicon.ico'}",
        f"--distpath={DIST}",
        f"--workpath={BUILD}",
        f"--specpath={ROOT}",
        # 只带运行时需要的模块，把用不上的大件排除掉
        # 注意：tkinter 绝对不能排除——原生界面靠它，排掉的话 exe 一启动就崩，
        # 而且 windowed 模式连报错都看不到（这个坑踩过一次）。
        "--exclude-module=unittest",
        "--exclude-module=numpy",
        "--exclude-module=pandas",
        # 这些是 pywebview 的可选后端，Windows 上用不到
        "--exclude-module=gi",
        "--exclude-module=PyQt5",
        "--exclude-module=PyQt6",
        "--exclude-module=PySide2",
        "--exclude-module=PySide6",
        "--exclude-module=qtpy",
        # 我们的包要打全（core 下都是动态 import 的）
        "--collect-submodules=core",
        "--collect-submodules=native",
        # tkinter 的 tcl/tk 运行时是按数据文件带的，必须显式收集
        "--collect-all=tkinter",
        # 原生窗口：pywebview + pythonnet。打包时必须显式收集，
        # 它们内部有大量按名字动态加载的模块和数据文件。
    ]
    cmd.append("--onefile" if mode == "onefile" else "--onedir")

    for src, dest in add_data:
        if not Path(src).exists():
            print(f"警告：资源不存在，跳过 {src}")
            continue
        cmd.append(f"--add-data={src}{';'}{dest}")
    cmd.append(str(ROOT / "app.py"))

    print(f"执行打包（{mode}），这需要一两分钟…\n")
    result = subprocess.run(cmd, cwd=str(ROOT))
    return result.returncode


def report() -> int:
    suffix = name_suffix()
    base_name = f"{EXE_STEM}{suffix}"
    exe = DIST / f"{base_name}.exe"
    portable = DIST / f"{base_name}-Portable" / f"{base_name}-Portable.exe"
    ok = False
    print("\n" + "=" * 60)
    if exe.exists():
        ok = True
        print(f"  单文件版：{exe}")
        print(f"             {exe.stat().st_size / (1024 * 1024):.1f} MB")
    if portable.exists():
        ok = True
        total = sum(f.stat().st_size for f in (DIST / f"{base_name}-Portable").rglob("*") if f.is_file())
        print(f"  便携版  ：{portable}")
        print(f"             整个文件夹 {total / (1024 * 1024):.1f} MB")
    if not ok:
        print("  打包失败：没有生成 exe。")
        return 1
    print("=" * 60)
    print("  双击即可运行，不需要安装 Python。")
    print("  单文件版首次启动会解压到 %TEMP%，约 1-2 秒；")
    print("  便携版不需要解压，启动更快，但要以文件夹形式分发。")
    print("  用户数据都在 %LOCALAPPDATA%\\WindowsErrorTranslator\\")
    return 0


def main() -> int:
    if not check_pyinstaller():
        return 1
    if "--fast" not in sys.argv:
        clean()
    for mode in ("onefile", "onedir"):
        code = build(mode)
        if code != 0:
            print(f"\nPyInstaller 返回 {code}（{mode}）")
            return code
    return report()


if __name__ == "__main__":
    raise SystemExit(main())
