"""知识库：加载、归一化、建索引、检索。

设计要点
--------
Windows 的同一个错误在用户眼里有十几种写法：

    0x0000000A / 0xa / 10 / IRQL_NOT_LESS_OR_EQUAL / 停止代码 0x0A
    5 / 0x00000005 / 0x80070005 / ERROR_ACCESS_DENIED / 拒绝访问
    事件 41 / Event ID 41 / Kernel-Power 41

所以索引不按"字符串"建，而是按"归一化后的语义 token"建：

    hex:<十进制整数>    —— 任何十六进制写法落到同一个桶
    dec:<十进制整数>    —— 用户直接看到的阿拉伯数字
    name:<大写名称>     —— bug check 名、宏名
    kw:<关键词>         —— 中文症状词，只做加权，不做主匹配

这样 `0x80070005` 与 `0x00000005`、`5` 会各自命中正确的条目，
而 `0xA` 与十进制 `10` 也不会互相污染（分属 hex/dec 两个命名空间）。
"""

from __future__ import annotations

import json
import re
import threading

from .paths import data_dir as _data_dir
from pathlib import Path
from typing import Any, Iterable

DATA_DIR = _data_dir()
KB_FILES = (
    "kb_bsod.json",
    "kb_win32.json",
    "kb_event.json",
    "kb_game.json",
    "kb_gfx.json",
    "kb_dotnet.json",
    "kb_tips.json",
)

_HEX_RE = re.compile(r"^0x([0-9a-fA-F]{1,16})$")
_DEC_RE = re.compile(r"^\d{1,10}$")
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_\-\.]{2,}$")

_lock = threading.RLock()


def _norm_keyword(text: str) -> str:
    """关键词归一化：去空白、转小写，中文保持原样。"""
    return re.sub(r"\s+", "", str(text)).lower()


class KnowledgeBase:
    """全部知识条目的容器 + 反查索引。"""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = data_dir or DATA_DIR
        self.entries: list[dict[str, Any]] = []
        self.by_id: dict[str, dict[str, Any]] = {}
        self.code_index: dict[str, list[str]] = {}
        self.keyword_index: dict[str, list[str]] = {}
        self.tag_index: dict[str, list[str]] = {}
        self.files_loaded: list[dict[str, Any]] = []
        self.errors: list[str] = []

    # ------------------------------------------------------------------ 加载
    def load(self) -> "KnowledgeBase":
        with _lock:
            self.entries.clear()
            self.by_id.clear()
            self.code_index.clear()
            self.keyword_index.clear()
            self.tag_index.clear()
            self.files_loaded.clear()
            self.errors.clear()

            for filename in KB_FILES:
                path = self.data_dir / filename
                if not path.exists():
                    self.errors.append(f"缺少数据文件: {filename}")
                    continue
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                except Exception as exc:  # noqa: BLE001 - 数据损坏不应让程序起不来
                    self.errors.append(f"{filename} 解析失败: {exc}")
                    continue

                items = payload.get("entries", payload if isinstance(payload, list) else [])
                if not isinstance(items, list):
                    self.errors.append(f"{filename} 结构异常")
                    continue

                added = 0
                for raw in items:
                    entry = self._normalize_entry(raw, filename)
                    if entry is None:
                        continue
                    self._register(entry)
                    added += 1
                self.files_loaded.append({"file": filename, "entries": added})
            self._dedupe_codes()
            return self

    def _dedupe_codes(self) -> None:
        """处理跨库的代码冲突。

        实测踩到的坑：游戏库把 `DXGI_ERROR_DEVICE_RESET` 也列进了
        "DEVICE_REMOVED" 条目的 codes（作为同族变体）。于是用户查 RESET 时，
        两条记录并列，按 id 排序反而选中了 REMOVED，答案就错了。

        规则：同一个代码被多个条目认领时，只保留**标题里就写着这个代码**的那条
        （它才是这条错误的正主），其余条目里删掉该代码。
        """
        if not self.entries:
            return
        owners: dict[str, list[dict[str, Any]]] = {}
        for entry in self.entries:
            for code in {_norm_keyword(c) for c in entry["codes"] if c.strip()}:
                owners.setdefault(code, []).append(entry)

        changed = False
        for norm_code, entries in owners.items():
            if len(entries) < 2:
                continue
            title_owners = [e for e in entries if norm_code in _norm_keyword(e["title"])]
            if len(title_owners) != 1:
                continue
            keep = title_owners[0]
            for entry in entries:
                if entry is keep:
                    continue
                before = len(entry["codes"])
                entry["codes"] = [c for c in entry["codes"] if _norm_keyword(c) != norm_code]
                if len(entry["codes"]) != before:
                    changed = True

        if not changed:
            return
        # 代码删了，索引必须重建，否则旧 token 还指向它
        self.code_index.clear()
        for entry in self.entries:
            tokens: set[str] = set()
            for code in entry["codes"]:
                tokens |= code_tokens(code)
            tokens |= code_tokens(entry["title"])
            for token in tokens:
                self.code_index.setdefault(token, []).append(entry["id"])

    def _normalize_entry(self, raw: Any, source: str) -> dict[str, Any] | None:
        if not isinstance(raw, dict):
            return None
        entry = dict(raw)
        eid = str(entry.get("id") or "").strip()
        if not eid:
            return None
        if eid in self.by_id:
            return None

        entry["id"] = eid
        entry["source"] = source
        entry["title"] = str(entry.get("title") or eid).strip()
        entry["category"] = str(entry.get("category") or "generic").strip().lower()
        entry["severity"] = str(entry.get("severity") or "medium").strip().lower()
        if entry["severity"] not in ("critical", "high", "medium", "low"):
            entry["severity"] = "medium"
        entry["plain"] = str(entry.get("plain") or "").strip()
        entry["meaning"] = str(entry.get("meaning") or "").strip()

        codes = entry.get("codes") or []
        if not isinstance(codes, list):
            codes = [codes]
        entry["codes"] = [str(c).strip() for c in codes if str(c).strip()]

        for field in ("causes", "keywords", "tags"):
            value = entry.get(field) or []
            if not isinstance(value, list):
                value = [value]
            entry[field] = [str(v).strip() for v in value if str(v).strip()]

        fixes = entry.get("fixes") or []
        if not isinstance(fixes, list):
            fixes = [fixes]
        clean_fixes: list[dict[str, str]] = []
        for fix in fixes:
            if isinstance(fix, str):
                clean_fixes.append({"title": fix, "detail": "", "cmd": ""})
            elif isinstance(fix, dict):
                clean_fixes.append(
                    {
                        "title": str(fix.get("title") or "").strip(),
                        "detail": str(fix.get("detail") or "").strip(),
                        "cmd": str(fix.get("cmd") or "").strip(),
                    }
                )
        entry["fixes"] = [f for f in clean_fixes if f["title"] or f["detail"] or f["cmd"]]
        return entry

    # ------------------------------------------------------------------ 索引
    def _register(self, entry: dict[str, Any]) -> None:
        eid = entry["id"]
        self.entries.append(entry)
        self.by_id[eid] = entry

        tokens: set[str] = set()
        for code in entry["codes"]:
            tokens |= code_tokens(code)
        # 标题若是纯代码样式，也当代码索引
        tokens |= code_tokens(entry["title"])
        for token in tokens:
            self.code_index.setdefault(token, []).append(eid)

        for kw in entry["keywords"]:
            if kw:
                self.keyword_index.setdefault(_norm_keyword(kw), []).append(eid)
        for tag in entry["tags"]:
            if tag:
                self.tag_index.setdefault(tag.lower(), []).append(eid)

    # ------------------------------------------------------------------ 检索
    def substring_scores(self, text: str) -> dict[str, int]:
        """整句短语匹配。

        有些报错根本不是"一个代码"，而是一句话：
            You must install .NET Desktop Runtime to run this application
            Unhandled Exception: EXCEPTION_ACCESS_VIOLATION reading address 0x0
        这类输入没法靠 token 归一化命中，只能拿知识库里的 codes 去原文里找。

        只匹配足够长、且含空格或点号的短语，避免 "dll" 这种词到处误伤。
        """
        haystack = _norm_keyword(text)
        if not haystack:
            return {}
        scores: dict[str, int] = {}
        for entry in self.entries:
            best = 0
            for code in entry["codes"]:
                probe = code.strip()
                if len(probe) < 8:
                    continue
                if not re.search(r"[\s\.\-_:]", probe):
                    continue  # 单个长单词交给 name token 处理
                norm = _norm_keyword(probe)
                if not norm:
                    continue
                if norm == haystack:
                    # 输入与知识库里的报错整句吻合：最强信号，压过"同义词"条目
                    best = max(best, 18)
                elif norm in haystack:
                    best = max(best, min(14, 6 + len(probe) // 10))
                elif len(haystack) >= 6 and haystack in norm and len(norm) <= len(haystack) * 2:
                    # 用户少打了前半句（"内存不能为 read" vs "该内存不能为 read"）
                    best = max(best, 7)
            if best:
                scores[entry["id"]] = best
        return scores

    def lookup_tokens(self, tokens: Iterable[str]) -> dict[str, int]:
        scores: dict[str, int] = {}
        for token in tokens:
            weight = token_weight(token)
            if weight <= 0:
                continue
            for eid in self.code_index.get(token, ()):
                scores[eid] = scores.get(eid, 0) + weight
        return scores

    def keyword_scores(self, text: str) -> dict[str, int]:
        """症状关键词加权：只在主匹配之外做补强/兜底。"""
        haystack = _norm_keyword(text)
        if not haystack:
            return {}
        scores: dict[str, int] = {}
        for kw, eids in self.keyword_index.items():
            if len(kw) < 2 or kw not in haystack:
                continue
            boost = 3 if len(kw) >= 4 else 2
            for eid in eids:
                scores[eid] = scores.get(eid, 0) + boost
        return scores

    def tag_scores(self, text: str) -> dict[str, int]:
        haystack = _norm_keyword(text)
        scores: dict[int, int] = {}
        for tag, eids in self.tag_index.items():
            if tag and tag in haystack:
                for eid in eids:
                    scores[eid] = scores.get(eid, 0) + 1
        return scores

    def get(self, entry_id: str) -> dict[str, Any] | None:
        return self.by_id.get(entry_id)

    def stats(self) -> dict[str, Any]:
        by_cat: dict[str, int] = {}
        for entry in self.entries:
            by_cat[entry["category"]] = by_cat.get(entry["category"], 0) + 1
        return {
            "total": len(self.entries),
            "by_category": by_cat,
            "codes_indexed": len(self.code_index),
            "files": self.files_loaded,
            "errors": self.errors,
        }

    def sample_ids(self, limit: int = 6) -> list[str]:
        """给「试试这些例子」用的稳定样本。"""
        preferred = [
            "bsod-irql-not-less-or-equal",
            "win32-5",
            "hresult-0x80040154",
        ]
        picked = [i for i in preferred if i in self.by_id]
        for entry in self.entries:
            if len(picked) >= limit:
                break
            if entry["severity"] in ("critical", "high") and entry["id"] not in picked:
                picked.append(entry["id"])
        return picked[:limit]


# ---------------------------------------------------------------------- 工具
def code_tokens(code: str) -> set[str]:
    """把一个代码字符串展开成所有可能的归一化 token。

    关于十六进制与十进制的交叉映射，这里有一条踩过的坑：

        给「十进制 → 十六进制」做交叉，会让 Win32 码 19（ERROR_WRITE_PROTECT）
        同时索引到 hex:25，于是用户的 0x00000019（BAD_POOL_HEADER）会命中两个
        完全不相干的知识条目。所以只做「十六进制 → 十进制」单向映射：
        用户写 0x00000019 时，也接受他写 25；但用户写 19 时，就按 Win32 码算。
    """
    out: set[str] = set()
    text = code.strip()
    if not text:
        return out

    t = text.replace(" ", "")
    lowered = t.lower()

    m = _HEX_RE.match(lowered)
    if m:
        value = int(m.group(1), 16)
        out.add(f"hex:{value}")
        if value <= 0xFFFF:
            out.add(f"dec:{value}")
        return out

    # 形如 "80070005"（不带 0x 的八位十六进制）
    if re.fullmatch(r"[0-9a-f]{8}", lowered) and re.search(r"[a-f]", lowered):
        value = int(lowered, 16)
        out.add(f"hex:{value}")
        return out

    if _DEC_RE.match(t):
        # 纯十进制：只当作十进制。裸数字误伤率已经够高，不能再扩散。
        out.add(f"dec:{int(t)}")
        return out

    # 宏名 / bug check 名 / DLL 名
    if _NAME_RE.match(t):
        out.add(f"name:{t.upper()}")
    compact = re.sub(r"[\s:：_\-]+", "", t).upper()
    if compact:
        out.add(f"name:{compact}")
    if re.search(r"event|事件|id", lowered):
        for num in re.findall(r"(\d{1,6})", t):
            out.add(f"dec:{int(num)}")
    return out


def token_weight(token: str) -> int:
    """不同来源的 token 可信度不同。"""
    if token.startswith("hex:"):
        value = int(token[4:])
        if value >= 0x80000000:
            return 12          # 0x8007xxxx / 0xC0000005 —— 极强信号
        if value >= 0x1000:
            return 11
        return 9               # 0xA 这种短码
    if token.startswith("name:"):
        return 13              # bug check 名字母串，几乎不会误伤
    if token.startswith("dec:"):
        return 4               # 裸数字误伤率高，只能当弱信号
    return 0


_kb: KnowledgeBase | None = None


def get_kb(reload: bool = False) -> KnowledgeBase:
    """进程内单例。"""
    global _kb
    with _lock:
        if _kb is None or reload:
            _kb = KnowledgeBase().load()
        return _kb
