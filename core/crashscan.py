"""批量扫描本机的崩溃记录。

作者: fidoshuima

用户真实的痛点是"电脑老是崩"，但一次只贴一个报错太慢。
这个模块把机器上现成的崩溃证据一次性收齐：

  · C:\\Windows\\Minidump 下的 .dmp（蓝屏内核转储）
  · %LOCALAPPDATA%\\CrashDumps 下的 .dmp（应用崩溃）
  · 事件日志里的 BugCheck / 应用程序错误 / Kernel-Power 41

然后逐个交给已有的 analyzer 分析，输出一张"这段时间到底崩了几次、都是什么原因"的清单。
这是本地软件才能做的事——在线问答拿不到这些文件。
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from . import analyzer, extractors

# 崩溃证据的默认位置
DUMP_DIRS = [
    Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Minidump",
    Path(os.environ.get("LOCALAPPDATA", "")) / "CrashDumps",
    Path(os.environ.get("SystemRoot", r"C:\Windows")) / "MEMORY.DMP",
]

MAX_DUMPS = 40
MAX_ANALYZE = 20


def _run_ps(script: str, timeout: float = 25.0) -> str:
    """跑一段 PowerShell，失败返回空串（不让扫描整体失败）。"""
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
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            continue
    return ""


def collect_dumps(limit: int = MAX_DUMPS) -> list[dict[str, Any]]:
    """列出能找到的崩溃转储文件，按时间倒序。"""
    found: list[dict[str, Any]] = []
    for target in DUMP_DIRS:
        if not target.exists():
            continue
        if target.is_file():
            candidates = [target]
        else:
            candidates = sorted(
                target.glob("*.dmp"), key=lambda p: p.stat().st_mtime, reverse=True
            )[:limit]
        for path in candidates:
            try:
                stat = path.stat()
            except OSError:
                continue
            found.append(
                {
                    "path": str(path),
                    "name": path.name,
                    "size": stat.st_size,
                    "time": time.strftime("%Y-%m-%d %H:%M", time.localtime(stat.st_mtime)),
                    "mtime": stat.st_mtime,
                    "kind": "kernel" if path.name.lower().endswith(("memory.dmp",)) or "Minidump" in str(path) else "app",
                }
            )
    found.sort(key=lambda x: x["mtime"], reverse=True)
    return found[:limit]


def collect_events(limit: int = 30) -> list[dict[str, Any]]:
    """抓最近的蓝屏/应用崩溃/意外关机事件。"""
    script = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[System.Text.Encoding]::UTF8
$ids = 1000,1001,41,6008,4101,1002
$list = @()
foreach ($e in (Get-WinEvent -FilterHashtable @{LogName='System','Application'; Id=$ids} -MaxEvents 60)) {
  $first = ("$($e.Message)" -split "`r?`n")[0]
  $list += [ordered]@{
    time = $e.TimeCreated.ToString('yyyy-MM-dd HH:mm')
    id = $e.Id
    provider = "$($e.ProviderName)"
    level = "$($e.LevelDisplayName)"
    msg = "$first"
  }
}
$list | ConvertTo-Json -Depth 3 -Compress
"""
    raw = _run_ps(script)
    if not raw:
        return []
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        import json

        data = json.loads(raw[start : end + 1])
    except Exception:  # noqa: BLE001
        return []
    if isinstance(data, dict):
        data = [data]
    return [{**item, "source": "event"} for item in data][:limit]


def _analyze_dump(entry: dict[str, Any]) -> dict[str, Any]:
    """读转储头，拿到停止码，交给分析引擎。"""
    path = Path(entry["path"])
    try:
        with path.open("rb") as fh:
            head = fh.read(0x2000)
    except OSError as exc:
        return {**entry, "ok": False, "error": f"读不了: {exc}"}

    meta = extractors.parse_crash_dump(head)
    bugcheck = meta.get("bugcheck", "")
    text = f"崩溃转储 {entry['name']}，停止码 {bugcheck}" if bugcheck else f"崩溃转储 {entry['name']}"

    # 顺带捞出涉及的内核模块名（minidump 里有模块清单）
    try:
        wide = extractors.extract_wide_strings(head, min_len=6, limit=2000)
        drivers = []
        for chunk in wide:
            for mod in re.findall(r"[A-Za-z0-9_\-\.]{3,64}\.(?:sys|dll)", chunk):
                if mod.lower() not in {d.lower() for d in drivers}:
                    drivers.append(mod)
            if len(drivers) >= 12:
                break
        if drivers:
            text += "，涉及模块 " + ", ".join(drivers[:8])
    except Exception:  # noqa: BLE001
        pass

    result = analyzer.get_analyzer().analyze(text)
    return {
        **entry,
        "ok": True,
        "bugcheck": bugcheck,
        "params": meta.get("parameters", []),
        "title": result["verdict"]["title"],
        "plain": result["verdict"]["plain"],
        "severity": result["verdict"]["severity"],
        "confidence": result["verdict"].get("confidence", 0),
        "kind": result["kind"],
    }


def scan(analyze_dumps: bool = True) -> dict[str, Any]:
    """汇总本机崩溃情况。"""
    dumps = collect_dumps()
    events = collect_events()

    analyzed: list[dict[str, Any]] = []
    if analyze_dumps:
        for entry in dumps[:MAX_ANALYZE]:
            analyzed.append(_analyze_dump(entry))

    # 按停止码汇总
    by_code: dict[str, dict[str, Any]] = {}
    for item in analyzed:
        code = item.get("bugcheck") or "(未识别)"
        slot = by_code.setdefault(code, {"code": code, "count": 0, "titles": set()})
        slot["count"] += 1
        slot["titles"].add(item.get("title", ""))
    for slot in by_code.values():
        slot["titles"] = sorted(t for t in slot["titles"] if t)

    # 事件按 ID 汇总
    by_event: dict[int, int] = {}
    for event in events:
        by_event[event["id"]] = by_event.get(event["id"], 0) + 1

    summary_bits = []
    if dumps:
        summary_bits.append(f"{len(dumps)} 个崩溃转储")
    if events:
        summary_bits.append(f"{len(events)} 条崩溃事件")
    if not summary_bits:
        summary_bits.append("没有找到崩溃记录")

    return {
        "ok": True,
        "dumps": dumps,
        "analyzed": analyzed,
        "events": events,
        "by_code": [
            {"code": k, "count": v["count"], "titles": v["titles"]}
            for k, v in sorted(by_code.items(), key=lambda kv: -kv[1]["count"])
        ],
        "by_event": [{"id": k, "count": v} for k, v in sorted(by_event.items(), key=lambda kv: -kv[1])],
        "summary": " · ".join(summary_bits),
        "security_note": "以下内容只在本机读取，不会上传。",
    }


__all__ = ["scan", "collect_dumps", "collect_events"]
