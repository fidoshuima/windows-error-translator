"""本地存储：设置项与分析历史（sqlite3，Python 标准库自带）。

数据全部留在本机 %LOCALAPPDATA%\\WindowsErrorTranslator\\wet.db，
不上传、不联网、不需要账号。这也是这个软件存在的理由之一：
崩溃转储和事件日志里往往带主机名、路径、用户名，不能往云端发。
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

APP_DIR_NAME = "WindowsErrorTranslator"
_DB_LOCK = threading.RLock()
_conn: sqlite3.Connection | None = None
_APP_DIR: Path | None = None

DEFAULT_SETTINGS: dict[str, Any] = {
    "theme": "auto",
    "perf_mode": "auto",
    "background_id": "user-sunquan",
    "bg_opacity": 100,
    "bg_blur": 0,
    "bg_auto_scrim": True,
    "accent_follow": True,
    "ai_enabled": False,
    "ai_base_url": "https://api.deepseek.com/v1",
    "ai_model": "deepseek-chat",
    "ai_api_key": "",
    "ai_timeout": 45,
    "ai_temperature": 0.3,
    "history_limit": 200,
    "auto_system_info": True,
    "last_input": "",
}


def app_dir() -> Path:
    """数据目录。写入失败时自动退到临时目录。

    为什么要兜底：如果用户曾经用管理员权限跑过一次，LOCALAPPDATA 下的这个子目录
    可能变成管理员独占。之后以普通权限启动就会报权限错误——表现是"不用管理员打不开"。
    这里先试标准位置，写不进去就换临时目录，保证程序永远能起来。
    """
    global _APP_DIR
    if _APP_DIR is not None:
        return _APP_DIR

    base = (
        os.environ.get("LOCALAPPDATA")
        or os.environ.get("APPDATA")
        or os.environ.get("USERPROFILE")
        or ""
    ).strip()

    # 关键：环境变量可能为空（精简环境、从服务/计划任务启动等），
    # 空串会让 Path("")/"WindowsErrorTranslator" 变成**相对路径**，
    # 于是数据被写到当前工作目录下——排查时看到日志跑到项目目录里就是这么来的。
    base_path = Path(base) if base else Path.home()
    if not base_path.is_absolute():
        base_path = Path.home()

    candidates = [base_path / APP_DIR_NAME]

    import tempfile

    candidates.append(Path(tempfile.gettempdir()) / APP_DIR_NAME)

    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / f".wet_probe_{os.getpid()}"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            _APP_DIR = candidate
            return candidate
        except OSError:
            continue

    # 都不行就只能硬着头皮用第一个，让上层报错
    _APP_DIR = candidates[0]
    return _APP_DIR


def db_path() -> Path:
    return app_dir() / "wet.db"


def _connect() -> sqlite3.Connection:
    global _conn
    with _DB_LOCK:
        if _conn is None:
            conn = sqlite3.connect(db_path(), check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    input_kind TEXT NOT NULL DEFAULT 'text',
                    query TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    plain TEXT NOT NULL DEFAULT '',
                    severity TEXT NOT NULL DEFAULT 'medium',
                    confidence REAL NOT NULL DEFAULT 0,
                    kind TEXT NOT NULL DEFAULT 'generic',
                    payload TEXT NOT NULL DEFAULT '{}'
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_history_created ON history(created_at DESC)")
            conn.commit()
            _conn = conn
        return _conn


# ------------------------------------------------------------------- 设置
def get_settings() -> dict[str, Any]:
    conn = _connect()
    with _DB_LOCK:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    data = dict(DEFAULT_SETTINGS)
    for row in rows:
        try:
            data[row["key"]] = json.loads(row["value"])
        except (json.JSONDecodeError, TypeError):
            data[row["key"]] = row["value"]
    # 对外不暴露明文 Key 全貌，但内部需要原值
    return data


def get_public_settings() -> dict[str, Any]:
    """给前端用的设置：API Key 只回传掩码。"""
    data = get_settings()
    key = str(data.get("ai_api_key") or "")
    data["ai_api_key_set"] = bool(key)
    data["ai_api_key"] = ("•" * 8 + key[-4:]) if len(key) > 4 else ("•" * len(key))
    return data


def save_settings(patch: dict[str, Any]) -> dict[str, Any]:
    conn = _connect()
    with _DB_LOCK:
        for key, value in patch.items():
            if key not in DEFAULT_SETTINGS:
                continue
            if key == "ai_api_key" and isinstance(value, str) and value.startswith("•"):
                continue  # 前端回传的是掩码，不要覆盖真实 Key
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value, ensure_ascii=False)),
            )
        conn.commit()
    return get_public_settings()


# ------------------------------------------------------------------- 历史
def add_history(result: dict[str, Any], query: str) -> int:
    conn = _connect()
    verdict = result.get("verdict", {})
    created = time.strftime("%Y-%m-%d %H:%M:%S")
    with _DB_LOCK:
        cursor = conn.execute(
            "INSERT INTO history(created_at, input_kind, query, title, plain, severity, confidence, kind, payload) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (
                created,
                str(result.get("extraction", {}).get("input_kind", "text")),
                query[:4000],
                str(verdict.get("title", ""))[:300],
                str(verdict.get("plain", ""))[:600],
                str(verdict.get("severity", "medium")),
                float(verdict.get("confidence", 0) or 0),
                str(result.get("kind", "generic")),
                json.dumps(result, ensure_ascii=False),
            ),
        )
        conn.commit()
        new_id = int(cursor.lastrowid)

        limit = int(get_settings().get("history_limit", 200) or 200)
        conn.execute(
            "DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT ?)",
            (max(20, limit),),
        )
        conn.commit()
    return new_id


def list_history(limit: int = 60, offset: int = 0, query: str = "") -> dict[str, Any]:
    conn = _connect()
    with _DB_LOCK:
        if query.strip():
            like = f"%{query.strip()}%"
            rows = conn.execute(
                "SELECT id, created_at, input_kind, title, plain, severity, confidence, kind, query "
                "FROM history WHERE title LIKE ? OR plain LIKE ? OR query LIKE ? "
                "ORDER BY id DESC LIMIT ? OFFSET ?",
                (like, like, like, limit, offset),
            ).fetchall()
            total = conn.execute(
                "SELECT COUNT(*) AS c FROM history WHERE title LIKE ? OR plain LIKE ? OR query LIKE ?",
                (like, like, like),
            ).fetchone()["c"]
        else:
            rows = conn.execute(
                "SELECT id, created_at, input_kind, title, plain, severity, confidence, kind, query "
                "FROM history ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            total = conn.execute("SELECT COUNT(*) AS c FROM history").fetchone()["c"]
    return {"items": [dict(row) for row in rows], "total": int(total)}


def get_history(entry_id: int) -> dict[str, Any] | None:
    conn = _connect()
    with _DB_LOCK:
        row = conn.execute("SELECT * FROM history WHERE id = ?", (entry_id,)).fetchone()
    if not row:
        return None
    data = dict(row)
    try:
        data["payload"] = json.loads(data.get("payload") or "{}")
    except json.JSONDecodeError:
        data["payload"] = {}
    return data


def delete_history(entry_id: int) -> bool:
    conn = _connect()
    with _DB_LOCK:
        conn.execute("DELETE FROM history WHERE id = ?", (entry_id,))
        conn.commit()
    return True


def clear_history() -> bool:
    conn = _connect()
    with _DB_LOCK:
        conn.execute("DELETE FROM history")
        conn.commit()
    return True


def stats() -> dict[str, Any]:
    conn = _connect()
    with _DB_LOCK:
        total = conn.execute("SELECT COUNT(*) AS c FROM history").fetchone()["c"]
        by_sev = {
            row["severity"]: row["c"]
            for row in conn.execute("SELECT severity, COUNT(*) AS c FROM history GROUP BY severity")
        }
    size = db_path().stat().st_size if db_path().exists() else 0
    return {"history_total": int(total), "by_severity": by_sev, "db_size": size, "db_path": str(db_path())}
