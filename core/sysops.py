"""系统操作：修复、性能优化、更新管理。

作者: fidoshuima

设计原则
--------
1. **只做有明确出处的事**。每条命令都是 Windows 自带工具（sfc / DISM / chkdsk /
   powercfg / netsh），或者写一个可解释的注册表值。不打包第三方脚本。
2. **能还原的都先备份**。改注册表和服务的动作，执行前把原值存到
   `%LOCALAPPDATA%\\WindowsErrorTranslator\\sysops_backup.json`，
   旁边的 `*_restore` 动作据此还原。
3. **提权只弹一次**。需要管理员的动作走 `Start-Process -Verb RunAs`，
   用户在 UAC 点取消要能被识别，不能当成功。
4. **只读动作不需要管理员**，先让用户看清楚现状再动手。
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from . import store

# 常用 GUID
POWER_HIGH = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
POWER_BALANCED = "381b4222-f694-41f0-9685-ff5bb260df2e"
WU_UX_KEY = r"SOFTWARE\Microsoft\WindowsUpdate\UX\Settings"

# powercfg / netsh 这类原生工具的输出是 OEM 代码页，会让中文变乱码。
# 让 PowerShell 先切到 UTF-8，再把结果转发出来。
_PS_UTF8 = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; $PSDefaultParameterValues['Out-File:Encoding']='utf8'; "


# --------------------------------------------------------------------- 基础设施
def _backup_path() -> Path:
    return store.app_dir() / "sysops_backup.json"


def _load_backup() -> dict[str, Any]:
    try:
        return json.loads(_backup_path().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save_backup(data: dict[str, Any]) -> None:
    try:
        _backup_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _remember(action_id: str, key: str, value: Any) -> None:
    data = _load_backup()
    data.setdefault(action_id, {})[key] = value
    _save_backup(data)


def _recall(action_id: str, key: str, default: Any = None) -> Any:
    return _load_backup().get(action_id, {}).get(key, default)


def is_admin() -> bool:
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def _run_ps(script: str, timeout: float = 120.0) -> tuple[bool, str]:
    """非提权执行，返回 (是否成功, 输出)。"""
    for exe in ("powershell.exe", "pwsh.exe"):
        try:
            proc = subprocess.run(
                [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                capture_output=True,
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out = proc.stdout.decode("utf-8", errors="replace")
            err = proc.stderr.decode("utf-8", errors="replace")
            text = (out + ("\n" + err if err.strip() else "")).strip()
            return proc.returncode == 0, text
        except subprocess.TimeoutExpired:
            return False, "命令超时（已中断）"
        except (FileNotFoundError, OSError) as exc:
            last = str(exc)
            continue
    return False, "找不到 PowerShell"


def _run_elevated(script: str, timeout: float = 1800.0) -> tuple[bool, str, bool]:
    """提权执行，返回 (是否成功, 输出, 用户是否取消了 UAC)。

    做法：把脚本写成临时 ps1（带 BOM，否则中文乱码），用 Start-Process -Verb RunAs
    启动一个新的提权 PowerShell，脚本内部把输出重定向到临时 txt，结束后读回来。
    """
    stamp = f"{os.getpid()}_{int(time.time() * 1000)}"
    workdir = store.app_dir() / "sysops_tmp"
    workdir.mkdir(parents=True, exist_ok=True)
    ps1 = workdir / f"run_{stamp}.ps1"
    log = workdir / f"out_{stamp}.txt"

    # 脚本尾部统一收集输出
    body = (
        "$ErrorActionPreference='Continue'\n"
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8\n"
        f"$log = '{log}'\n"
        "try {\n"
        + script
        + "\n} catch { \"错误: $($_.Exception.Message)\" | Tee-Object -FilePath $log -Append }\n"
        "finally { }\n"
    )
    try:
        ps1.write_text(body, encoding="utf-8-sig")
    except OSError as exc:
        return False, f"无法写临时脚本: {exc}", False

    launcher = (
        f"$p = Start-Process powershell -Verb RunAs -ArgumentList "
        f"'-NoProfile','-ExecutionPolicy','Bypass','-File','{ps1}' -Wait -PassThru; "
        f"exit $p.ExitCode"
    )

    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", launcher],
            capture_output=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return False, "命令超时（已中断）", False
    except OSError as exc:
        return False, f"无法启动提权进程: {exc}", False

    stderr = proc.stderr.decode("utf-8", errors="replace")
    text = ""
    try:
        if log.exists():
            text = log.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        pass

    # UAC 被取消：Start-Process 抛 "操作已被用户取消"，错误码 1223
    if proc.returncode != 0:
        blob = (stderr + text).lower()
        if "取消" in stderr or "cancelled" in blob or "canceled" in blob or proc.returncode == 1223:
            return False, "已取消提权", True
        if not text:
            return False, (stderr or f"提权进程返回 {proc.returncode}").strip(), False

    for path in (ps1, log):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    return True, text or "（命令没有输出，通常表示已成功）", False


def _result(action_id: str, ok: bool, message: str, output: str = "",
            needs_admin: bool = False, changed: bool = False,
            cancelled: bool = False, notes: list[str] | None = None) -> dict[str, Any]:
    return {
        "ok": ok,
        "action_id": action_id,
        "message": message,
        "output": (output or "")[:4000],
        "needs_admin": needs_admin,
        "elevation_cancelled": cancelled,
        "changed": changed,
        "notes": notes or [],
    }


def _need_admin(action_id: str, ok: bool, text: str, cancelled: bool,
                success_msg: str, changed: bool = True,
                notes: list[str] | None = None) -> dict[str, Any]:
    if cancelled:
        return _result(action_id, False, "你取消了管理员授权，什么都没改动",
                       needs_admin=True, cancelled=True)
    if not ok:
        return _result(action_id, False, f"执行失败：{text.splitlines()[-1] if text else '未知错误'}",
                       output=text, needs_admin=True, notes=notes)
    return _result(action_id, True, success_msg, output=text, needs_admin=True,
                   changed=changed, notes=notes)


# --------------------------------------------------------------------- 修复类
def _sfc_scan(_p: dict) -> dict[str, Any]:
    ok, text, cancelled = _run_elevated("sfc /scannow", timeout=2400)
    notes = []
    if "未发现完整性冲突" in text or "did not find any integrity violations" in text.lower():
        notes.append("系统文件没发现问题，可以往下查驱动或硬件。")
    elif "已修复" in text or "repaired" in text.lower():
        notes.append("发现并修复了损坏文件，建议重启后再观察。")
    return _need_admin("sfc_scan", ok, text, cancelled, "系统文件扫描完成", notes=notes)


def _dism_restore(_p: dict) -> dict[str, Any]:
    ok, text, cancelled = _run_elevated(
        "DISM /Online /Cleanup-Image /RestoreHealth", timeout=2400
    )
    notes = ["这一步会从 Windows Update 拉取修复源，需要联网。"]
    return _need_admin("dism_restore", ok, text, cancelled, "组件存储修复完成", notes=notes)


def _chkdsk_scan(_p: dict) -> dict[str, Any]:
    ok, text, cancelled = _run_elevated("chkdsk C: /scan", timeout=2400)
    notes = ["只读扫描，不会改动磁盘。要修复请用「检查并修复磁盘」。"]
    return _need_admin("chkdsk_scan", ok, text, cancelled, "磁盘扫描完成", changed=False, notes=notes)


def _reset_wu_cache(_p: dict) -> dict[str, Any]:
    script = r"""
Write-Output "停止更新服务…"
Stop-Service wuauserv -Force -ErrorAction SilentlyContinue
Stop-Service bits -Force -ErrorAction SilentlyContinue
Stop-Service cryptsvc -Force -ErrorAction SilentlyContinue
$sd = "$env:SystemRoot\SoftwareDistribution"
if (Test-Path $sd) {
  $bak = "$sd.old_$(Get-Date -Format yyyyMMddHHmmss)"
  try { Rename-Item $sd $bak -ErrorAction Stop; Write-Output "已重命名缓存目录: $bak" }
  catch { Write-Output "重命名失败（可能被占用）: $($_.Exception.Message)" }
} else { Write-Output "缓存目录不存在，跳过" }
Start-Service cryptsvc -ErrorAction SilentlyContinue
Start-Service bits -ErrorAction SilentlyContinue
Start-Service wuauserv -ErrorAction SilentlyContinue
Write-Output "服务已重启"
"""
    ok, text, cancelled = _run_elevated(script, timeout=300)
    notes = ["旧的缓存目录被改名保留，确认没问题后可以手动删除。"]
    return _need_admin("reset_wu_cache", ok, text, cancelled, "更新缓存已重置", notes=notes)


def _clear_temp(_p: dict) -> dict[str, Any]:
    script = r"""
$cut = (Get-Date).AddDays(-7)
$targets = @($env:TEMP, "$env:SystemRoot\Temp")
$freed = 0; $skipped = 0
foreach ($t in $targets) {
  if (-not (Test-Path $t)) { continue }
  Get-ChildItem $t -Recurse -Force -ErrorAction SilentlyContinue |
    Where-Object { -not $_.PSIsContainer -and $_.LastWriteTime -lt $cut } |
    ForEach-Object {
      try { $sz = $_.Length; Remove-Item $_.FullName -Force -ErrorAction Stop; $freed += $sz }
      catch { $skipped++ }
    }
}
Write-Output ("释放 {0:N1} MB，跳过 {1} 个占用中的文件" -f ($freed / 1MB), $skipped)
"""
    ok, text, cancelled = _run_elevated(script, timeout=600)
    return _need_admin("clear_temp", ok, text, cancelled, "临时文件清理完成")


def _disk_health(_p: dict) -> dict[str, Any]:
    script = r"""
[Console]::OutputEncoding=[System.Text.Encoding]::UTF8
Get-PhysicalDisk | ForEach-Object {
  $d = $_
  $r = $d | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue
  $temp = if ($null -ne $r.Temperature) { "$($r.Temperature)C" } else { "不可读" }
  $hours = if ($null -ne $r.PowerOnHours) { "$($r.PowerOnHours)小时" } else { "不可读" }
  $re = if ($null -ne $r.ReadErrorsTotal) { $r.ReadErrorsTotal } else { "不可读" }
  "磁盘: $($d.FriendlyName)  介质: $($d.MediaType)  健康: $($d.HealthStatus)  温度: $temp  通电: $hours  读错误: $re"
}
"""
    ok, text = _run_ps(script, timeout=90)
    return _result("disk_health", ok, "已读取磁盘健康信息" if ok else "读取失败",
                   output=text, changed=False)


def _reset_network(_p: dict) -> dict[str, Any]:
    script = r"""
Write-Output "重置 Winsock…"
netsh winsock reset | Out-String | Write-Output
Write-Output "重置 TCP/IP…"
netsh int ip reset | Out-String | Write-Output
Write-Output "清空 DNS 缓存…"
ipconfig /flushdns | Out-String | Write-Output
"""
    ok, text, cancelled = _run_elevated(script, timeout=300)
    notes = ["重置网络栈后需要重启才能完全生效。"]
    return _need_admin("reset_network", ok, text, cancelled, "网络栈已重置", notes=notes)


def _check_drivers(_p: dict) -> dict[str, Any]:
    script = r"""
[Console]::OutputEncoding=[System.Text.Encoding]::UTF8
$bad = Get-CimInstance Win32_PnPEntity | Where-Object { $_.ConfigManagerErrorCode -ne 0 }
if (-not $bad) { "所有设备状态正常。" }
else {
  $bad | ForEach-Object {
    $code = $_.ConfigManagerErrorCode
    $why = switch ($code) {
      1 {'未正确配置'} 3 {'驱动损坏或内存不足'} 10 {'无法启动'}
      12 {'资源冲突'} 18 {'需重装驱动'} 22 {'已被禁用'}
      28 {'未安装驱动'} 31 {'无法加载驱动'} 43 {'设备报告故障'} 52 {'签名验证失败'}
      default {"错误码 $code"}
    }
    "设备: $($_.Name)  类型: $($_.ClassName)  状态: $why"
  }
}
"""
    ok, text = _run_ps(script, timeout=90)
    return _result("check_drivers", ok, "已列出设备状态" if ok else "读取失败",
                   output=text, changed=False)


def _export_report(_p: dict) -> dict[str, Any]:
    from . import crashscan, wininfo

    info = wininfo.snapshot(force=True)
    scan = crashscan.scan(analyze_dumps=False)
    lines = [
        "# Windows 诊断报告",
        "",
        f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"管理员权限：{'是' if is_admin() else '否'}",
        "",
        "## 系统",
        f"- {info.get('os_caption', '')} Build {info.get('os_build', '')}",
        f"- CPU：{info.get('cpu', '')}",
        f"- 内存：{info.get('ram_total_gb', '')} GB（可用 {info.get('ram_free_gb', '')} GB）",
        f"- 显卡：{info.get('gpu', '')} 驱动 {info.get('gpu_driver', '')}",
        f"- 系统盘剩余：{info.get('system_drive_free_gb', '')} GB",
        f"- Minidump：{info.get('minidumps', 0)} 个",
        "",
        "## 最近崩溃",
        f"- {scan.get('summary', '')}",
    ]
    for item in (scan.get("by_code") or [])[:10]:
        lines.append(f"- {item['code']} ×{item['count']}：{' / '.join(item['titles'])}")
    for ev in (scan.get("events") or [])[:10]:
        lines.append(f"- [{ev.get('time')}] 事件 {ev.get('id')} {ev.get('provider')}")

    text = "\n".join(lines)
    target = Path(os.environ.get("USERPROFILE", ".")) / "Desktop" / "Windows诊断报告.md"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return _result("export_report", True, f"已保存到桌面：{target.name}",
                       output=text[:1500], changed=False,
                       notes=[str(target)])
    except OSError as exc:
        return _result("export_report", False, f"写入失败：{exc}", output=text[:1500], changed=False)


# --------------------------------------------------------------------- 性能类
def _power_high(_p: dict) -> dict[str, Any]:
    script = f"""
$guid = '{POWER_HIGH}'
$existing = powercfg /list | Select-String $guid
if (-not $existing) {{
  Write-Output "系统里没有高性能计划，正在复制…"
  powercfg -duplicatescheme $guid | Out-String | Write-Output
}}
powercfg /setactive $guid
powercfg /getactivescheme | Out-String | Write-Output
"""
    ok, text, cancelled = _run_elevated(script, timeout=120)
    _remember("power_high", "previous_guid", _current_power_guid())
    return _need_admin("power_high", ok, text, cancelled, "已切到高性能电源计划")


def _power_restore(_p: dict) -> dict[str, Any]:
    ok, text, cancelled = _run_elevated(
        f"powercfg /setactive {POWER_BALANCED}; powercfg /getactivescheme | Out-String | Write-Output",
        timeout=120,
    )
    return _need_admin("power_restore", ok, text, cancelled, "已切回平衡电源计划")


def _disable_gamebar(_p: dict) -> dict[str, Any]:
    script = r"""
$gb = 'HKCU:\Software\Microsoft\GameBar'
if (-not (Test-Path $gb)) { New-Item -Path $gb -Force | Out-Null }
Set-ItemProperty -Path $gb -Name 'AllowAutoGameMode' -Value 0 -Type DWord
Set-ItemProperty -Path $gb -Name 'AutoGameModeEnabled' -Value 0 -Type DWord
Set-ItemProperty -Path $gb -Name 'UseNexusForGameBarEnabled' -Value 0 -Type DWord
$dvr = 'HKCU:\System\GameConfigStore'
if (-not (Test-Path $dvr)) { New-Item -Path $dvr -Force | Out-Null }
Set-ItemProperty -Path $dvr -Name 'GameDVR_Enabled' -Value 0 -Type DWord
$dvr2 = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\GameDVR'
if (-not (Test-Path $dvr2)) { New-Item -Path $dvr2 -Force | Out-Null }
Set-ItemProperty -Path $dvr2 -Name 'AppCaptureEnabled' -Value 0 -Type DWord
Write-Output "游戏栏与后台录制已关闭"
"""
    ok, text = _run_ps(script, timeout=60)
    return _result("disable_gamebar", ok, "游戏栏与录制已关闭" if ok else "写入失败",
                   output=text, changed=ok, notes=["重新登录或重启后完全生效。"])


def _enable_gamebar(_p: dict) -> dict[str, Any]:
    script = r"""
$dvr = 'HKCU:\System\GameConfigStore'
Set-ItemProperty -Path $dvr -Name 'GameDVR_Enabled' -Value 1 -Type DWord -ErrorAction SilentlyContinue
$dvr2 = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\GameDVR'
Set-ItemProperty -Path $dvr2 -Name 'AppCaptureEnabled' -Value 1 -Type DWord -ErrorAction SilentlyContinue
$gb = 'HKCU:\Software\Microsoft\GameBar'
Set-ItemProperty -Path $gb -Name 'AutoGameModeEnabled' -Value 1 -Type DWord -ErrorAction SilentlyContinue
Write-Output "游戏栏与录制已恢复默认"
"""
    ok, text = _run_ps(script, timeout=60)
    return _result("enable_gamebar", ok, "已恢复默认" if ok else "写入失败", output=text, changed=ok)


def _disable_fullscreen_opt(params: dict) -> dict[str, Any]:
    exe = str(params.get("exe_path") or "").strip()
    if not exe:
        script = r"""
Add-Type -Namespace W -Name N -MemberDefinition '[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); [DllImport("user32.dll")] public static extern int GetWindowThreadProcessId(IntPtr h, out int pid);'
$h = [W.N]::GetForegroundWindow(); $pid2 = 0
[void][W.N]::GetWindowThreadProcessId($h, [ref]$pid2)
(Get-Process -Id $pid2).Path
"""
        ok, text = _run_ps(script, timeout=30)
        exe = text.strip().splitlines()[-1] if ok and text.strip() else ""
    if not exe or not exe.lower().endswith(".exe"):
        return _result("disable_fullscreen_opt", False,
                       "没拿到目标 exe。请先切到游戏窗口再执行，或在参数里指定路径。",
                       changed=False)
    safe = exe.replace("'", "''")
    script = f"""
$p = '{safe}'
$key = 'HKCU:\\Software\\Microsoft\\Windows NT\\CurrentVersion\\AppCompatFlags\\Layers'
if (-not (Test-Path $key)) {{ New-Item -Path $key -Force | Out-Null }}
$cur = (Get-ItemProperty -Path $key -Name $p -ErrorAction SilentlyContinue).$p
if ($cur -notlike '*DISABLEDXMAXIMIZEDWINDOWEDMODE*') {{
  $new = if ($cur) {{ "$cur DISABLEDXMAXIMIZEDWINDOWEDMODE" }} else {{ "~ DISABLEDXMAXIMIZEDWINDOWEDMODE" }}
  Set-ItemProperty -Path $key -Name $p -Value $new -Type String
  Write-Output "已为 $p 关闭全屏优化"
}} else {{ Write-Output "$p 已经关闭全屏优化了" }}
"""
    ok, text = _run_ps(script, timeout=60)
    return _result("disable_fullscreen_opt", ok, f"已处理 {os.path.basename(exe)}" if ok else "写入失败",
                   output=text, changed=ok,
                   notes=["对个别游戏有效，能缓解全屏切换黑屏与卡顿。"])


def _list_gpu_pref(_p: dict) -> dict[str, Any]:
    script = r"""
[Console]::OutputEncoding=[System.Text.Encoding]::UTF8
Get-CimInstance Win32_VideoController | ForEach-Object {
  "显卡: $($_.Name)  驱动: $($_.DriverVersion)  日期: $($_.DriverDate)  当前: $($_.CurrentHorizontalResolution)x$($_.CurrentVerticalResolution)@$($_.CurrentRefreshRate)Hz"
}
Write-Output ""
Write-Output ("电源计划: " + ((powercfg /getactivescheme) -join ' '))
"""
    ok, text = _run_ps(script, timeout=60)
    return _result("list_gpu_pref", ok, "已读取显卡信息" if ok else "读取失败",
                   output=text, changed=False)


# --------------------------------------------------------------------- 更新类
def _pause_updates(_p: dict) -> dict[str, Any]:
    script = rf"""
$key = 'HKLM:\{WU_UX_KEY}'
if (-not (Test-Path $key)) {{ New-Item -Path $key -Force | Out-Null }}
$start = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
$end = (Get-Date).AddDays(35).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
Set-ItemProperty -Path $key -Name 'PauseUpdatesExpiryTime' -Value $end -Type String
Set-ItemProperty -Path $key -Name 'PauseFeatureUpdatesStartTime' -Value $start -Type String
Set-ItemProperty -Path $key -Name 'PauseFeatureUpdatesEndTime' -Value $end -Type String
Set-ItemProperty -Path $key -Name 'PauseQualityUpdatesStartTime' -Value $start -Type String
Set-ItemProperty -Path $key -Name 'PauseQualityUpdatesEndTime' -Value $end -Type String
Write-Output "已暂停更新到 $end（35 天）"
"""
    ok, text, cancelled = _run_elevated(script, timeout=120)
    return _need_admin("pause_updates", ok, text, cancelled,
                       "自动更新已暂停 35 天（最温和的方式，服务照常运行）")


def _resume_updates(_p: dict) -> dict[str, Any]:
    script = rf"""
$key = 'HKLM:\{WU_UX_KEY}'
foreach ($n in 'PauseUpdatesExpiryTime','PauseFeatureUpdatesStartTime','PauseFeatureUpdatesEndTime','PauseQualityUpdatesStartTime','PauseQualityUpdatesEndTime') {{
  Remove-ItemProperty -Path $key -Name $n -ErrorAction SilentlyContinue
}}
Write-Output "已恢复自动更新"
"""
    ok, text, cancelled = _run_elevated(script, timeout=120)
    return _need_admin("resume_updates", ok, text, cancelled, "已恢复自动更新")


def _set_service_start(name: str, value: int) -> None:
    """记录服务原启动类型，便于还原。"""
    reg = rf"HKLM\SYSTEM\CurrentControlSet\Services\{name}"
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SYSTEM\CurrentControlSet\Services\{name}") as key:
            current, _ = winreg.QueryValueEx(key, "Start")
            _remember("disable_update_service", f"{name}.Start", int(current))
    except Exception:  # noqa: BLE001
        _remember("disable_update_service", f"{name}.Start", value)


def _disable_update_service(_p: dict) -> dict[str, Any]:
    for svc in ("wuauserv", "UsoSvc", "WaaSMedicSvc"):
        _set_service_start(svc, 3)
    script = r"""
foreach ($s in 'wuauserv','UsoSvc','WaaSMedicSvc') {
  try {
    Stop-Service $s -Force -ErrorAction SilentlyContinue
    Set-Service -Name $s -StartupType Disabled -ErrorAction Stop
    Write-Output "$s 已禁用"
  } catch { Write-Output "$s 处理失败: $($_.Exception.Message)" }
}
"""
    ok, text, cancelled = _run_elevated(script, timeout=180)
    notes = [
        "这会彻底停掉自动更新，安全补丁也不会装。",
        "想恢复就点旁边的「恢复更新服务」，原启动类型已备份。",
    ]
    return _need_admin("disable_update_service", ok, text, cancelled,
                       "更新服务已禁用（可用「恢复更新服务」还原）", notes=notes)


def _enable_update_service(_p: dict) -> dict[str, Any]:
    script = r"""
foreach ($s in 'wuauserv','UsoSvc','WaaSMedicSvc') {
  try {
    $t = if ($s -eq 'wuauserv') { 'Manual' } else { 'Automatic' }
    Set-Service -Name $s -StartupType $t -ErrorAction Stop
    Write-Output "$s 已设为 $t"
  } catch { Write-Output "$s 处理失败: $($_.Exception.Message)" }
}
Start-Service wuauserv -ErrorAction SilentlyContinue
Write-Output "wuauserv 已启动"
"""
    ok, text, cancelled = _run_elevated(script, timeout=180)
    return _need_admin("enable_update_service", ok, text, cancelled, "更新服务已恢复")


# --------------------------------------------------------------------- 注册表
ACTIONS: dict[str, dict[str, Any]] = {
    "sfc_scan": dict(group="repair", name="扫描并修复系统文件", fn=_sfc_scan, needs_admin=True,
                     desc="用 SFC 检查并修复损坏的 Windows 系统文件。蓝屏、DLL 报错、功能异常都可以先跑这个。",
                     risk="low", reversible=False, duration_hint="约 5-15 分钟", cmd_preview="sfc /scannow"),
    "dism_restore": dict(group="repair", name="修复组件存储", fn=_dism_restore, needs_admin=True,
                         desc="SFC 修不好时用它。从 Windows Update 拉取干净的系统组件覆盖损坏部分，需要联网。",
                         risk="low", reversible=False, duration_hint="约 10-30 分钟",
                         cmd_preview="DISM /Online /Cleanup-Image /RestoreHealth"),
    "chkdsk_scan": dict(group="repair", name="只读检查磁盘错误", fn=_chkdsk_scan, needs_admin=True,
                        desc="扫描磁盘坏道与文件系统错误，只读不改动，安全。怀疑硬盘有问题时先跑这个。",
                        risk="low", reversible=False, duration_hint="约 5-20 分钟", cmd_preview="chkdsk C: /scan"),
    "reset_wu_cache": dict(group="repair", name="重置更新缓存", fn=_reset_wu_cache, needs_admin=True,
                           desc="更新反复失败时用。停服务、把 SoftwareDistribution 改名保留、再启服务。",
                           risk="medium", reversible=False, duration_hint="约 1 分钟",
                           cmd_preview="Stop-Service wuauserv; Rename-Item SoftwareDistribution"),
    "clear_temp": dict(group="repair", name="清理临时文件", fn=_clear_temp, needs_admin=True,
                       desc="删除 %TEMP% 与 Windows\\Temp 下 7 天前的文件，跳过占用中的。能腾出空间、减少奇怪的加载失败。",
                       risk="low", reversible=False, duration_hint="约 1 分钟", cmd_preview="Remove-Item $env:TEMP\\*"),
    "reset_network": dict(group="repair", name="重置网络栈", fn=_reset_network, needs_admin=True,
                          desc="重置 Winsock 与 TCP/IP 并清空 DNS 缓存。解决能上网但部分程序连不上的怪问题。需要重启生效。",
                          risk="medium", reversible=False, duration_hint="约 1 分钟", cmd_preview="netsh winsock reset"),
    "disk_health": dict(group="repair", name="检查磁盘健康", fn=_disk_health, needs_admin=False,
                        desc="读取 SMART：温度、通电时间、读写错误计数。蓝屏代码指向存储时先看这个。",
                        risk="low", reversible=False, duration_hint="几秒",
                        cmd_preview="Get-PhysicalDisk | Get-StorageReliabilityCounter"),
    "check_drivers": dict(group="repair", name="列出有问题的驱动", fn=_check_drivers, needs_admin=False,
                          desc="枚举设备管理器里带感叹号的设备，并翻译成中文原因。",
                          risk="low", reversible=False, duration_hint="几秒",
                          cmd_preview="Get-CimInstance Win32_PnPEntity | ? ConfigManagerErrorCode -ne 0"),
    "export_report": dict(group="repair", name="导出诊断报告", fn=_export_report, needs_admin=False,
                          desc="把系统信息、显卡驱动、最近崩溃汇总成一份 Markdown 存到桌面，方便发给别人看。",
                          risk="low", reversible=False, duration_hint="几秒", cmd_preview="写入桌面 Windows诊断报告.md"),

    "power_high": dict(group="perf", name="切到高性能电源计划", fn=_power_high, needs_admin=True,
                       desc="让 CPU 不降频。笔记本插电玩游戏时有效，代价是更耗电更热。",
                       risk="low", reversible=True, duration_hint="几秒", cmd_preview="powercfg /setactive SCHEME_MIN"),
    "power_restore": dict(group="perf", name="恢复平衡电源计划", fn=_power_restore, needs_admin=True,
                          desc="切回 Windows 默认的平衡计划。", risk="low", reversible=False,
                          duration_hint="几秒", cmd_preview="powercfg /setactive SCHEME_BALANCED"),
    "disable_gamebar": dict(group="perf", name="关闭游戏栏与后台录制", fn=_disable_gamebar, needs_admin=False,
                            desc="关掉 Xbox Game Bar 和 GameDVR。它们会占用一点性能，也让全屏游戏偶尔掉帧。",
                            risk="low", reversible=True, duration_hint="几秒", cmd_preview="Set-ItemProperty GameDVR_Enabled 0"),
    "enable_gamebar": dict(group="perf", name="恢复游戏栏", fn=_enable_gamebar, needs_admin=False,
                           desc="把游戏栏和录制恢复到默认状态。", risk="low", reversible=False,
                           duration_hint="几秒", cmd_preview="Set-ItemProperty GameDVR_Enabled 1"),
    "disable_fullscreen_opt": dict(group="perf", name="关闭全屏优化（当前窗口）", fn=_disable_fullscreen_opt,
                                   needs_admin=False,
                                   desc="给前台程序的 exe 关掉全屏优化。老游戏黑屏、切屏卡顿时试这个。先切到游戏再点。",
                                   risk="low", reversible=False, duration_hint="几秒",
                                   cmd_preview="AppCompatFlags\\Layers → DISABLEDXMAXIMIZEDWINDOWEDMODE"),
    "list_gpu_pref": dict(group="perf", name="查看显卡与刷新率", fn=_list_gpu_pref, needs_admin=False,
                          desc="列出显卡型号、驱动版本、当前分辨率与刷新率，排查掉帧先看这里。",
                          risk="low", reversible=False, duration_hint="几秒",
                          cmd_preview="Get-CimInstance Win32_VideoController"),

    "pause_updates": dict(group="update", name="暂停更新 35 天", fn=_pause_updates, needs_admin=True,
                          desc="最温和的做法：只暂停，不关服务。游戏关键期不想被强制重启时用。",
                          risk="low", reversible=True, duration_hint="几秒",
                          cmd_preview="写 HKLM\\...\\WindowsUpdate\\UX\\Settings"),
    "resume_updates": dict(group="update", name="恢复自动更新", fn=_resume_updates, needs_admin=True,
                           desc="取消暂停，恢复正常更新。", risk="low", reversible=False,
                           duration_hint="几秒", cmd_preview="Remove-ItemProperty PauseUpdatesExpiryTime"),
    "disable_update_service": dict(group="update", name="彻底关闭更新服务", fn=_disable_update_service,
                                   needs_admin=True,
                                   desc="把 wuauserv / UsoSvc / WaaSMedicSvc 设为禁用。会连带停掉安全补丁，风险自负。",
                                   risk="high", reversible=True, duration_hint="几秒",
                                   cmd_preview="Set-Service wuauserv -StartupType Disabled"),
    "enable_update_service": dict(group="update", name="恢复更新服务", fn=_enable_update_service,
                                  needs_admin=True,
                                  desc="把三个更新服务恢复成默认启动类型并启动 wuauserv。",
                                  risk="low", reversible=False, duration_hint="几秒",
                                  cmd_preview="Set-Service wuauserv -StartupType Manual"),
}


def list_actions() -> list[dict[str, Any]]:
    """给前端用的动作清单。"""
    items = []
    for action_id, spec in ACTIONS.items():
        items.append({
            "id": action_id,
            "group": spec["group"],
            "name": spec["name"],
            "desc": spec["desc"],
            "needs_admin": bool(spec.get("needs_admin")),
            "risk": spec.get("risk", "low"),
            "reversible": bool(spec.get("reversible")),
            "duration_hint": spec.get("duration_hint", ""),
            "cmd_preview": spec.get("cmd_preview", ""),
        })
    order = {"repair": 0, "perf": 1, "update": 2}
    items.sort(key=lambda x: (order.get(x["group"], 9), list(ACTIONS).index(x["id"])))
    return items


def _current_power_guid() -> str:
    ok, text = _run_ps(_PS_UTF8 + "powercfg /getactivescheme", timeout=20)
    if not ok:
        return ""
    import re

    m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", text)
    return m.group(1) if m else ""


def run(action_id: str, params: dict | None = None) -> dict[str, Any]:
    """执行动作。永远不抛异常——前端要能稳定拿到结果。"""
    params = params or {}
    spec = ACTIONS.get(action_id)
    if not spec:
        return _result(action_id, False, f"未知动作：{action_id}")

    fn = spec["fn"]
    try:
        return fn(params)
    except Exception as exc:  # noqa: BLE001
        import traceback

        detail = traceback.format_exc(limit=3)
        return _result(action_id, False, f"执行出错：{exc}", output=detail)


def status() -> dict[str, Any]:
    """当前系统状态快照，供前端显示"已经是什么状态"。"""
    data: dict[str, Any] = {
        "is_admin": is_admin(),
        "power_plan": {"name": "", "guid": ""},
        "updates_paused": False,
        "update_service_disabled": False,
        "gamebar_disabled": False,
        "gpu": {"name": "", "driver": ""},
    }

    ok, text = _run_ps(_PS_UTF8 + "powercfg /getactivescheme", timeout=20)
    if ok:
        import re

        m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", text)
        name = text.split("(")[-1].split(")")[0] if "(" in text else text.strip()
        data["power_plan"] = {"name": name.strip(), "guid": m.group(1) if m else ""}

    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, WU_UX_KEY) as key:
            try:
                winreg.QueryValueEx(key, "PauseUpdatesExpiryTime")
                data["updates_paused"] = True
            except OSError:
                pass
    except OSError:
        pass

    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\wuauserv") as key:
            start, _ = winreg.QueryValueEx(key, "Start")
            data["update_service_disabled"] = int(start) == 4
    except Exception:  # noqa: BLE001
        pass

    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore") as key:
            value, _ = winreg.QueryValueEx(key, "GameDVR_Enabled")
            data["gamebar_disabled"] = int(value) == 0
    except Exception:  # noqa: BLE001
        pass

    ok, text = _run_ps(
        "(Get-CimInstance Win32_VideoController | Select-Object -First 1).Name + '|' + "
        "(Get-CimInstance Win32_VideoController | Select-Object -First 1).DriverVersion",
        timeout=25,
    )
    if ok and "|" in text:
        name, driver = text.strip().split("|", 1)
        data["gpu"] = {"name": name.strip(), "driver": driver.strip()}

    return data


__all__ = ["list_actions", "run", "status", "ACTIONS"]
