"""安装 / 卸载逻辑（无界面，供程序本体和图形安装器共用）。

作者: fidoshuima

为什么不用 PyInstaller 的单文件 exe 做安装器
--------------------------------------------
单文件 exe 启动时要先把自己解压到 %TEMP%。这台机器上实测量产过这个问题：
  · 子进程被策略/杀软拦下时，解压目录建不出来 → 弹 "Could not create temporary directory"
  · 无控制台的 windowed 程序连报错都看不到，表现就是"双击没反应"

所以安装这件事改成**在已有的程序里执行**：目录形态的 exe 不需要解压，
`程序.exe --install` 直接完成复制/建快捷方式/写注册表，没有任何自解压环节。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import winreg
from pathlib import Path

APP_NAME = "Windows报错人话翻译器"
APP_VERSION = "1.1.0"
PUBLISHER = "fidoshuima"
EXE_NAME = "WindowsErrorTranslator-Portable.exe"
SHORTCUT_NAME = "Windows报错人话翻译器"
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_NAME}"


def install_root() -> Path:
    """程序自己所在的目录（目录形态下就是安装源）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def default_target() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "Programs" / "WindowsErrorTranslator"


def target_candidates() -> list[Path]:
    """按优先级列出可能的安装位置。

    默认放在 %LOCALAPPDATA%\\Programs 下；某些机器（组策略、沙箱、精简系统）
    这个位置写不进去，就退到用户目录根部——那里几乎总是可写，也不需要管理员。
    """
    local = os.environ.get("LOCALAPPDATA")
    profile = os.environ.get("USERPROFILE") or str(Path.home())
    out: list[Path] = []
    if local:
        out.append(Path(local) / "Programs" / "WindowsErrorTranslator")
    out.append(Path(profile) / "WindowsErrorTranslator")
    return out


def _writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".wet_write_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def pick_target(preferred: Path | None = None) -> Path:
    """挑一个真的能写的安装目录。"""
    if preferred is not None:
        return preferred
    for candidate in target_candidates():
        if _writable_dir(candidate):
            return candidate
    return target_candidates()[-1]


def user_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "WindowsErrorTranslator"


def shortcut_paths() -> dict[str, Path]:
    desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
    start_menu = (
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    )
    return {
        "desktop": desktop / f"{SHORTCUT_NAME}.lnk",
        "startmenu": start_menu / f"{SHORTCUT_NAME}.lnk",
    }


def make_shortcut(link: Path, target: Path, workdir: Path, icon: Path | None = None) -> bool:
    icon_part = f"$s.IconLocation = '{icon}'" if icon and icon.exists() else ""
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{link}'); "
        f"$s.TargetPath = '{target}'; "
        f"$s.WorkingDirectory = '{workdir}'; "
        f"$s.Description = '{APP_NAME}'; "
        f"{icon_part}; $s.Save()"
    )
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode == 0 and link.exists()
    except (OSError, subprocess.TimeoutExpired):
        return False


def write_uninstall_entry(install_dir: Path) -> bool:
    exe = install_dir / EXE_NAME
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
            winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, PUBLISHER)
            winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
            winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(exe))
            size_kb = sum(f.stat().st_size for f in install_dir.rglob("*") if f.is_file()) // 1024
            winreg.SetValueEx(key, "EstimatedSize", 0, winreg.REG_DWORD, size_kb)
            winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(
                key, "UninstallString", 0, winreg.REG_SZ,
                f'"{exe}" --uninstall',
            )
        return True
    except OSError:
        return False


def remove_uninstall_entry() -> None:
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except OSError:
        pass


def install(target: Path | None = None, desktop: bool = True, start_menu: bool = True) -> tuple[bool, str]:
    """把当前目录复制到安装位置并注册。"""
    source = install_root()
    # 没指定目录时自动挑一个能写的（避免在受限机器上直接失败）
    target = pick_target(target)

    src_exe = source / EXE_NAME
    if not src_exe.exists():
        # 兼容直接从源码运行
        candidates = list(source.glob("*.exe"))
        if not candidates:
            return False, f"安装源不完整：{source} 里没有主程序。"
        src_exe = candidates[0]

    if source.resolve() == target.resolve():
        # 已经在安装位置，只补快捷方式和注册表
        made = _make_links(target / src_exe.name, target, desktop, start_menu)
        write_uninstall_entry(target)
        return True, "已在安装位置，已刷新快捷方式与注册信息。" + (f"\n快捷方式：{made}" if made else "")

    try:
        target.mkdir(parents=True, exist_ok=True)
        # 复制整个目录（跳过正在使用的旧文件）
        for item in source.iterdir():
            if item.name in {".git", "__pycache__", "dist", "build", "tests", "tools"}:
                continue
            dest = target / item.name
            try:
                if item.is_dir():
                    shutil.copytree(item, dest, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, dest)
            except (OSError, shutil.Error):
                continue
    except PermissionError as exc:
        return False, (
            f"没有权限写入：{target}\n\n"
            "请换一个位置，例如 D:\\Apps\\WindowsErrorTranslator，\n"
            "或直接用默认位置（用户目录，不需要管理员）。\n\n"
            f"原始错误：{exc}"
        )
    except OSError as exc:
        return False, f"复制失败：{exc}"

    exe = target / src_exe.name
    made = _make_links(exe, target, desktop, start_menu)
    reg_ok = write_uninstall_entry(target)

    detail = [f"安装位置：{target}"]
    if made:
        detail.append(f"已创建快捷方式：{'、'.join(made)}")
    else:
        detail.append(
            "⚠ 快捷方式没有创建成功。程序已经装好，"
            f"可以直接运行：{exe}"
        )
    if not desktop and not start_menu:
        detail.append("（按你的设置跳过了快捷方式）")

    if reg_ok:
        detail.append("已写入卸载信息，可在「程序和功能」里卸载。")
    else:
        detail.append(
            "⚠ 卸载信息没写进注册表。可以通过「卸载.bat」或直接删除安装目录来卸载。"
        )
    return True, "\n".join(detail)


def _make_links(exe: Path, workdir: Path, desktop: bool, start_menu: bool) -> list[str]:
    links = shortcut_paths()
    icon = workdir / "app.ico"
    made: list[str] = []
    if desktop and make_shortcut(links["desktop"], exe, workdir, icon):
        made.append("桌面")
    if start_menu and make_shortcut(links["startmenu"], exe, workdir, icon):
        made.append("开始菜单")
    return made


def uninstall(remove_data: bool = False) -> tuple[bool, str]:
    notes: list[str] = []

    for link in shortcut_paths().values():
        try:
            link.unlink(missing_ok=True)
        except OSError:
            pass

    # 先读安装位置，再删注册表（顺序反了会删错目录）
    install_dir: Path | None = None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            install_dir = Path(winreg.QueryValueEx(key, "InstallLocation")[0])
    except OSError:
        pass
    if install_dir is None:
        here = install_root()
        install_dir = here if (here / EXE_NAME).exists() else default_target()

    remove_uninstall_entry()

    if install_root().resolve() == install_dir.resolve():
        notes.append("程序正在运行，删除会在退出后完成。")
        _schedule_self_delete(install_dir)
    else:
        shutil.rmtree(install_dir, ignore_errors=True)
        if install_dir.exists():
            notes.append(f"部分文件未删除，可手动清理：{install_dir}")

    if remove_data:
        shutil.rmtree(user_data_dir(), ignore_errors=True)
        notes.append("用户数据已删除。")
    else:
        notes.append(f"用户数据保留在：{user_data_dir()}")

    return True, "\n".join(notes)


def _schedule_self_delete(target: Path) -> None:
    script = f'ping 127.0.0.1 -n 3 >nul & rmdir /s /q "{target}"'
    try:
        subprocess.Popen(["cmd.exe", "/c", script],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        pass


__all__ = [
    "install", "uninstall", "default_target", "user_data_dir",
    "shortcut_paths", "APP_NAME", "APP_VERSION",
]
