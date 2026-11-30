"""安装器 / 卸载器。

作者: fidoshuima

为什么需要它
------------
直接拷一个 exe 到别人电脑上会遇到几个具体问题：
  · 单文件版每次启动都要把自己解压到 %TEMP%，那个目录被限制时就起不来；
  · 没有快捷方式，用户得自己去文件夹里翻；
  · 控制面板里没有卸载入口，装完就删不干净；
  · 没有安装形态的 exe，SmartScreen 更容易拦。

所以做成安装器：把便携版整目录复制到安装位置（不需要解压），
建桌面与开始菜单快捷方式，写注册表卸载项，并提供卸载功能。

用法
----
    Setup.exe                     图形界面安装
    Setup.exe --silent --dir D:\\X 静默安装到指定目录（自动化测试用）
    Setup.exe --uninstall         图形界面卸载
    Setup.exe --uninstall --silent 静默卸载
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tkinter as tk
import winreg
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

APP_NAME = "Windows报错人话翻译器"
APP_VERSION = "1.1.0"
PUBLISHER = "fidoshuima"
EXE_NAME = "WindowsErrorTranslator-Portable.exe"
SHORTCUT_NAME = "Windows报错人话翻译器"
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_NAME}"

LOG_PATH = Path(os.environ.get("TEMP", ".")) / "wet_setup.log"


def log(message: str) -> None:
    """安装器是 windowed 程序，print 看不到，统一写日志便于排查。"""
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(f"[{__import__('time').strftime('%H:%M:%S')}] {message}\n")
    except OSError:
        pass


BG = "#131315"
CARD = "#1E1E22"
TEXT = "#ECEEF6"
TEXT2 = "#A3A8BE"
TEXT3 = "#6C7189"
ACCENT = "#A8C7FA"
ACCENT_BG = "#23324A"


# ------------------------------------------------------------------ 路径
def payload_path() -> Path | None:
    """安装负载（压缩后的程序目录）。"""
    if getattr(sys, "frozen", False):
        candidate = Path(getattr(sys, "_MEIPASS", "")) / "payload.zip"
    else:
        candidate = Path(__file__).resolve().parent.parent / "build" / "payload.zip"
    return candidate if candidate.exists() else None


def self_path() -> Path:
    return Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve()


def default_target() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "Programs" / "WindowsErrorTranslator"


def user_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "WindowsErrorTranslator"


# ------------------------------------------------------------------ 快捷方式
def make_shortcut(link: Path, target: Path, workdir: Path, icon: Path | None = None) -> bool:
    """用 PowerShell 的 WScript.Shell 建 .lnk（标准库没有快捷方式 API）。"""
    icon_part = f"$s.IconLocation = '{icon}'" if icon and icon.exists() else ""
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{link}'); "
        f"$s.TargetPath = '{target}'; "
        f"$s.WorkingDirectory = '{workdir}'; "
        f"$s.Description = '{APP_NAME}'; "
        f"{icon_part}; "
        "$s.Save()"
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


def shortcuts() -> dict[str, Path]:
    desktop = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
    start_menu = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    return {
        "desktop": desktop / f"{SHORTCUT_NAME}.lnk",
        "startmenu": start_menu / f"{SHORTCUT_NAME}.lnk",
    }


# ------------------------------------------------------------------ 注册表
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
                f'"{self_path()}" --uninstall',
            )
        return True
    except OSError:
        return False


def remove_uninstall_entry() -> bool:
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


# ------------------------------------------------------------------ 安装/卸载
def install(target: Path, make_desktop: bool, make_start: bool,
            on_progress=None) -> tuple[bool, str]:
    """执行安装。返回 (成功, 说明)。"""
    log(f"开始安装到 {target}")
    payload = payload_path()
    log(f"payload = {payload}")
    if payload is None:
        return False, "安装包损坏：找不到程序文件（payload.zip）。"

    def step(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    try:
        step("准备安装目录…")
        target.mkdir(parents=True, exist_ok=True)

        step("复制程序文件…")
        log("解压 payload")
        with zipfile.ZipFile(payload) as zf:
            names = zf.namelist()
            if not names:
                return False, "安装包内容为空。"
            zf.extractall(target)

        exe = target / EXE_NAME
        if not exe.exists():
            # 兼容：压缩包内可能多一层目录
            found = list(target.rglob(EXE_NAME))
            if found:
                exe = found[0]
                target = exe.parent
            else:
                return False, "复制完成但找不到主程序。"

        step("创建快捷方式…")
        links = shortcuts()
        icon = target / "app.ico"
        created = []
        if make_desktop:
            if make_shortcut(links["desktop"], exe, target, icon):
                created.append("桌面")
        if make_start:
            if make_shortcut(links["startmenu"], exe, target, icon):
                created.append("开始菜单")

        step("注册卸载信息…")
        write_uninstall_entry(target)

        detail = f"安装位置：{target}"
        if created:
            detail += f"\n已创建快捷方式：{'、'.join(created)}"
        log("安装完成")
        return True, detail
    except PermissionError as exc:
        log(f"安装失败（权限） {exc}")
        return False, (
            f"没有权限写入：{target}\n\n"
            "请换一个位置，例如：\n"
            "  D:\\Apps\\WindowsErrorTranslator\n"
            "  或直接使用默认位置（在用户目录下，不需要管理员权限）\n\n"
            f"原始错误：{exc}"
        )
    except (OSError, zipfile.BadZipFile) as exc:
        log(f"安装失败 {exc}")
        return False, f"安装失败：{exc}"


def uninstall(remove_data: bool = False, on_progress=None) -> tuple[bool, str]:
    def step(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    notes = []
    step("删除快捷方式…")
    for link in shortcuts().values():
        try:
            link.unlink(missing_ok=True)
        except OSError:
            pass

    # 必须先读安装位置再删注册表，否则读不到，就会去删默认目录而留下真实文件。
    step("读取安装位置…")
    install_dir = None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            install_dir = Path(winreg.QueryValueEx(key, "InstallLocation")[0])
            log(f"注册表里的安装位置: {install_dir}")
    except OSError:
        log("注册表里没有安装位置，退回默认目录")

    if install_dir is None:
        # 兜底：如果卸载器自己就在某个目录里，就删它所在目录
        here = self_path().parent
        if (here / EXE_NAME).exists():
            install_dir = here
        else:
            install_dir = default_target()
    log(f"将删除目录: {install_dir}")

    step("清理注册表…")
    remove_uninstall_entry()

    step("删除程序文件…")
    here = self_path().parent
    if here.resolve() == install_dir.resolve():
        notes.append("程序正在运行，部分文件会在退出后删除。")
        _schedule_self_delete(install_dir)
    else:
        shutil.rmtree(install_dir, ignore_errors=True)
        if install_dir.exists():
            notes.append(f"部分文件删除失败，可手动删除：{install_dir}")

    if remove_data:
        step("删除用户数据…")
        shutil.rmtree(user_data_dir(), ignore_errors=True)
        notes.append("用户数据（历史记录、设置）已删除。")
    else:
        notes.append(f"用户数据保留在：{user_data_dir()}")

    return True, "\n".join(notes)


def _schedule_self_delete(target: Path) -> None:
    """让 cmd 等本进程退出后再删目录。"""
    script = (
        f'ping 127.0.0.1 -n 3 >nul & rmdir /s /q "{target}"'
    )
    try:
        subprocess.Popen(["cmd.exe", "/c", script],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        pass


# ------------------------------------------------------------------ 环境检查
def check_prereqs() -> list[str]:
    """装之前先看看这台机器缺什么。"""
    issues: list[str] = []
    if sys.getwindowsversion().major < 10:
        issues.append("系统版本低于 Windows 10，部分功能可能不可用")

    browsers = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
    ]
    if not any(p.exists() for p in browsers):
        issues.append("没有找到 Edge，界面会用系统默认浏览器打开（通常没问题）")
    return issues


# ------------------------------------------------------------------ 图形界面
class Wizard:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} 安装程序")
        self.root.geometry("560x380")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)

        self.target_var = tk.StringVar(value=str(default_target()))
        self.desktop_var = tk.BooleanVar(value=True)
        self.start_var = tk.BooleanVar(value=True)
        self.launch_var = tk.BooleanVar(value=True)

        self._build()
        self._center()

    def _center(self) -> None:
        self.root.update_idletasks()
        w, h = 560, 380
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 3
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _build(self) -> None:
        tk.Label(self.root, text=APP_NAME, bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w", padx=28, pady=(24, 2))
        tk.Label(self.root, text=f"版本 {APP_VERSION} · 开发者 {PUBLISHER} · MIT 许可",
                 bg=BG, fg=TEXT3, font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=28)

        body = tk.Frame(self.root, bg=CARD, highlightbackground="#33333A", highlightthickness=1)
        body.pack(fill="both", expand=True, padx=28, pady=16)

        tk.Label(body, text="安装位置", bg=CARD, fg=TEXT2,
                 font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=16, pady=(14, 4))
        row = tk.Frame(body, bg=CARD)
        row.pack(fill="x", padx=16)
        tk.Entry(row, textvariable=self.target_var, bg="#26262B", fg=TEXT, insertbackground=TEXT,
                 relief="flat", font=("Consolas", 9)).pack(side="left", fill="x", expand=True, ipady=5)
        tk.Button(row, text="浏览", relief="flat", bd=0, bg="#2E2E34", fg=TEXT2,
                  font=("Microsoft YaHei UI", 9), padx=12, pady=4,
                  command=self._browse).pack(side="left", padx=(8, 0))

        for text, var in (("创建桌面快捷方式", self.desktop_var),
                          ("创建开始菜单快捷方式", self.start_var),
                          ("安装完成后立即启动", self.launch_var)):
            tk.Checkbutton(body, text=text, variable=var, bg=CARD, fg=TEXT2,
                           selectcolor="#26262B", activebackground=CARD,
                           activeforeground=TEXT, font=("Microsoft YaHei UI", 9),
                           anchor="w").pack(fill="x", padx=12, pady=1)

        issues = check_prereqs()
        if issues:
            tk.Label(body, text="注意：" + "；".join(issues), bg=CARD, fg="#FDD663",
                     font=("Microsoft YaHei UI", 8), wraplength=480,
                     justify="left").pack(anchor="w", padx=16, pady=(6, 0))

        self.status = tk.Label(body, text="", bg=CARD, fg=TEXT3,
                               font=("Microsoft YaHei UI", 8), wraplength=480, justify="left")
        self.status.pack(anchor="w", padx=16, pady=(6, 0))

        foot = tk.Frame(self.root, bg=BG)
        foot.pack(fill="x", padx=28, pady=(0, 20))
        self.btn = tk.Button(foot, text="安装", relief="flat", bd=0, bg=ACCENT_BG, fg=ACCENT,
                             font=("Microsoft YaHei UI", 10, "bold"), padx=26, pady=7,
                             activebackground=ACCENT_BG, activeforeground=ACCENT,
                             command=self._install)
        self.btn.pack(side="right")
        tk.Button(foot, text="取消", relief="flat", bd=0, bg="#26262B", fg=TEXT2,
                  font=("Microsoft YaHei UI", 10), padx=20, pady=7,
                  command=self.root.destroy).pack(side="right", padx=(0, 8))

    def _browse(self) -> None:
        chosen = filedialog.askdirectory(initialdir=str(default_target().parent))
        if chosen:
            self.target_var.set(str(Path(chosen) / "WindowsErrorTranslator"))

    def _install(self) -> None:
        self.btn.configure(state="disabled", text="安装中…")
        target = Path(self.target_var.get().strip() or default_target())

        def progress(msg: str) -> None:
            self.status.configure(text=msg)
            self.root.update_idletasks()

        ok, detail = install(target, self.desktop_var.get(), self.start_var.get(), progress)
        self.btn.configure(state="normal", text="安装")
        if not ok:
            messagebox.showerror("安装失败", detail)
            return

        self.status.configure(text="安装完成")
        if messagebox.showinfo("安装完成", detail + "\n\n是否立即启动？"):
            exe = target / EXE_NAME
            if not exe.exists():
                found = list(target.rglob(EXE_NAME))
                exe = found[0] if found else None
            if exe:
                try:
                    subprocess.Popen([str(exe)], cwd=str(exe.parent))
                except OSError:
                    pass
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


class UninstallWizard:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(f"卸载 {APP_NAME}")
        self.root.geometry("480x260")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.remove_data = tk.BooleanVar(value=False)

        tk.Label(self.root, text=f"卸载 {APP_NAME}", bg=BG, fg=TEXT,
                 font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w", padx=26, pady=(24, 6))
        tk.Label(self.root, text="将删除程序文件、快捷方式与注册信息。", bg=BG, fg=TEXT2,
                 font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=26)
        tk.Checkbutton(self.root, text="同时删除我的历史记录与设置", variable=self.remove_data,
                       bg=BG, fg=TEXT2, selectcolor="#26262B", activebackground=BG,
                       activeforeground=TEXT, font=("Microsoft YaHei UI", 9),
                       anchor="w").pack(anchor="w", padx=22, pady=14)

        foot = tk.Frame(self.root, bg=BG)
        foot.pack(fill="x", padx=26, side="bottom", pady=20)
        tk.Button(foot, text="卸载", relief="flat", bd=0, bg="#3A2326", fg="#F2B8B5",
                  font=("Microsoft YaHei UI", 10, "bold"), padx=24, pady=7,
                  command=self._do).pack(side="right")
        tk.Button(foot, text="取消", relief="flat", bd=0, bg="#26262B", fg=TEXT2,
                  font=("Microsoft YaHei UI", 10), padx=18, pady=7,
                  command=self.root.destroy).pack(side="right", padx=(0, 8))

    def _do(self) -> None:
        ok, detail = uninstall(self.remove_data.get())
        if ok:
            messagebox.showinfo("卸载完成", detail or "已卸载。")
        else:
            messagebox.showerror("卸载失败", detail)
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


# ------------------------------------------------------------------ 入口
def _arg(name: str) -> str | None:
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
    return None


def main() -> int:
    log(f"启动参数: {sys.argv[1:]}")
    silent = "--silent" in sys.argv
    if "--uninstall" in sys.argv:
        if silent:
            ok, detail = uninstall("--remove-data" in sys.argv)
            print(detail)
            return 0 if ok else 1
        UninstallWizard().run()
        return 0

    if silent:
        target = Path(_arg("--dir") or default_target())
        ok, detail = install(target, True, True, lambda m: print(m))
        print(detail)
        return 0 if ok else 1

    Wizard().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
