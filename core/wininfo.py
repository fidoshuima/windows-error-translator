"""系统信息快照。

为什么需要它：同一个错误码在不同机器上的成因差别很大。
「0x0000007A 内核数据入页错误」在一台 8 年机械盘的机器上几乎一定是硬盘坏道，
在新 NVMe 机器上更可能是内存或驱动。把机器现状一起带进分析上下文，
结论才有针对性——这也是本地软件相对在线问答的优势：它看得见你的机器。

实现上只用 PowerShell + CIM，不装任何依赖；任何一段查询失败都不影响整体，
拿不到就不显示，绝不让快照把主流程拖死。
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from typing import Any

_CACHE_TTL = 30.0
_cache: dict[str, Any] = {"ts": 0.0, "data": None}
_lock = threading.RLock()

SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$out = [ordered]@{}

$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1

$out.os_caption   = "$($os.Caption)"
$out.os_version   = "$($os.Version)"
$out.os_build     = "$($os.BuildNumber)"
$out.os_arch      = "$($os.OSArchitecture)"
$out.hostname     = "$($env:COMPUTERNAME)"
$out.user         = "$($env:USERNAME)"
$out.install_date = if ($os.InstallDate) { $os.InstallDate.ToString('yyyy-MM-dd') } else { '' }

if ($os.LastBootUpTime) {
    $span = (Get-Date) - $os.LastBootUpTime
    $out.uptime = "{0}天{1}小时{2}分" -f [int]$span.TotalDays, $span.Hours, $span.Minutes
}
if ($os.TotalVisibleMemorySize) {
    $out.ram_total_gb = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1)
    $out.ram_free_gb  = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
}
if ($cpu) {
    $out.cpu = "$($cpu.Name)".Trim()
    $out.cpu_cores = "$($cpu.NumberOfCores)核$($cpu.NumberOfLogicalProcessors)线程"
}

$gpu = Get-CimInstance Win32_VideoController | Select-Object -First 1
if ($gpu) {
    $out.gpu = "$($gpu.Name)"
    $out.gpu_driver = "$($gpu.DriverVersion) / $($gpu.DriverDate)"
}

$disks = @()
foreach ($d in (Get-CimInstance Win32_DiskDrive)) {
    $disks += [ordered]@{
        model  = "$($d.Model)".Trim()
        size_gb = [math]::Round($d.Size / 1GB, 1)
        status = "$($d.Status)"
    }
}
$out.disks = $disks

$sysDrive = $env:SystemDrive
if (-not $sysDrive) { $sysDrive = 'C:' }
$vol = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$sysDrive'"
if ($vol) {
    $out.system_drive_free_gb = [math]::Round($vol.FreeSpace / 1GB, 1)
    $out.system_drive_total_gb = [math]::Round($vol.Size / 1GB, 1)
}

$sb = Get-CimInstance Win32_ComputerSystem
$out.model = "$($sb.Manufacturer) $($sb.Model)".Trim()

$errs = @()
foreach ($e in (Get-WinEvent -FilterHashtable @{LogName='System'; Level=1,2} -MaxEvents 6)) {
    $msg = "$($e.Message)" -split "`r?`n" | Select-Object -First 1
    $errs += [ordered]@{
        time     = $e.TimeCreated.ToString('yyyy-MM-dd HH:mm')
        id       = $e.Id
        provider = "$($e.ProviderName)"
        message  = "$msg".Trim()
        level    = "$($e.LevelDisplayName)"
    }
}
$out.recent_errors = $errs

$bsodCount = 0
try {
    $bsodCount = (Get-WinEvent -FilterHashtable @{LogName='System'; Id=41,1001,1000} -MaxEvents 200 -ErrorAction Stop |
                 Where-Object { $_.ProviderName -match 'Kernel-Power|BugCheck|Application Error' }).Count
} catch { $bsodCount = 0 }
$out.crash_event_count = $bsodCount

$out.minidumps = 0
$dumpDir = Join-Path $env:SystemRoot 'Minidump'
if (Test-Path $dumpDir) {
    $out.minidumps = (Get-ChildItem $dumpDir -Filter *.dmp -ErrorAction SilentlyContinue).Count
    $latest = Get-ChildItem $dumpDir -Filter *.dmp -ErrorAction SilentlyContinue |
              Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($latest) {
        $out.latest_dump = $latest.FullName
        $out.latest_dump_time = $latest.LastWriteTime.ToString('yyyy-MM-dd HH:mm')
    }
}

$out.pending_reboot = Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending'

$out | ConvertTo-Json -Depth 5 -Compress
"""


def _run_ps(script: str, timeout: float = 20.0) -> str:
    for exe in ("powershell.exe", "pwsh.exe"):
        try:
            proc = subprocess.run(
                [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                capture_output=True,
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            text = proc.stdout.decode("utf-8", errors="replace").strip()
            if text:
                return text
            err = proc.stderr.decode("utf-8", errors="replace").strip()
            if err:
                return ""
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            continue
    return ""


def snapshot(force: bool = False) -> dict[str, Any]:
    """返回系统快照。带 30 秒缓存，避免频繁调用拖慢界面。"""
    with _lock:
        now = time.time()
        if not force and _cache["data"] is not None and now - float(_cache["ts"]) < _CACHE_TTL:
            return _cache["data"]

    data: dict[str, Any] = {"available": False, "error": "", "collected_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    raw = _run_ps(SCRIPT)
    if raw:
        # 有时 PowerShell 会在 JSON 前面输出 BOM 或杂字符，截取第一个 { 到最后
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            try:
                parsed = json.loads(raw[start : end + 1])
                data.update(parsed)
                data["available"] = True
            except json.JSONDecodeError as exc:
                data["error"] = f"系统信息解析失败: {exc}"
        else:
            data["error"] = "系统信息输出格式异常"
    else:
        data["error"] = "无法调用 PowerShell 获取系统信息"

    data["summary"] = _summary(data)
    with _lock:
        _cache["ts"] = time.time()
        _cache["data"] = data
    return data


def _summary(data: dict[str, Any]) -> str:
    bits: list[str] = []
    if data.get("os_caption"):
        bits.append(f"{data['os_caption']} (Build {data.get('os_build', '?')})")
    if data.get("ram_total_gb"):
        bits.append(f"内存 {data['ram_total_gb']}GB")
    if data.get("system_drive_free_gb") is not None:
        bits.append(f"系统盘剩余 {data['system_drive_free_gb']}GB")
    if data.get("gpu"):
        bits.append(str(data["gpu"]))
    if data.get("minidumps"):
        bits.append(f"Minidump {data['minidumps']} 个")
    return " · ".join(bits)


def context_for_ai(data: dict[str, Any]) -> str:
    """把快照压成一段给模型看的短文本，避免把整块 JSON 塞进上下文。"""
    lines: list[str] = []
    if data.get("available"):
        lines.append(f"操作系统: {data.get('os_caption')} Build {data.get('os_build')} {data.get('os_arch')}")
        if data.get("model"):
            lines.append(f"机型: {data.get('model')}")
        if data.get("cpu"):
            lines.append(f"CPU: {data.get('cpu')} {data.get('cpu_cores', '')}")
        if data.get("ram_total_gb"):
            lines.append(f"内存: {data.get('ram_total_gb')}GB 总 / {data.get('ram_free_gb')}GB 可用")
        if data.get("gpu"):
            lines.append(f"显卡: {data.get('gpu')} 驱动 {data.get('gpu_driver', '')}")
        for disk in (data.get("disks") or [])[:3]:
            lines.append(f"磁盘: {disk.get('model')} {disk.get('size_gb')}GB 状态 {disk.get('status')}")
        if data.get("system_drive_free_gb") is not None:
            lines.append(
                f"系统盘: 剩余 {data.get('system_drive_free_gb')}GB / 共 {data.get('system_drive_total_gb')}GB"
            )
        if data.get("uptime"):
            lines.append(f"已运行: {data.get('uptime')}")
        if data.get("minidumps"):
            lines.append(f"Minidump 数量: {data.get('minidumps')}")
        errors = data.get("recent_errors") or []
        for err in errors[:4]:
            msg = re.sub(r"\s+", " ", str(err.get("message", "")))[:120]
            lines.append(f"近期系统错误: [{err.get('time')}] {err.get('provider')} 事件{err.get('id')} — {msg}")
    return "\n".join(lines)


__all__ = ["snapshot", "context_for_ai"]
