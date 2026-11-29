"""生成 data/kb_bsod.json —— 蓝屏停止码知识库。

作者: fidoshuima

为什么用脚本而不是手写 JSON：条目里大量重复的结构（codes 的三种写法、
fixes 的排序约定），用列表定义能保证格式统一，也方便以后批量校验和翻译。
运行：python tools/gen_bsod.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "data" / "kb_bsod.json"

# (标题, 短码, 严重度, 大白话, 机制, [原因], [(步骤标题, 说明, 命令或None)], [关键词], [标签])
ENTRIES: list[dict] = []


def add(title, code, severity, plain, meaning, causes, fixes, keywords, tags=("蓝屏",)):
    """短码自动展开成 0x0000000A / 0xA / 名称 三种写法。"""
    short = code
    full = "0x%08X" % short
    short_hex = "0x%X" % short
    codes = [full, short_hex, title]
    if short_hex.upper() != short_hex:
        codes.append(short_hex.upper())
    fixed = []
    for item in fixes:
        step, detail, cmd = (item + (None,))[:3] if len(item) < 3 else item
        entry = {"title": step, "detail": detail}
        if cmd:
            entry["cmd"] = cmd
        fixed.append(entry)
    ENTRIES.append(
        {
            "id": "bsod-" + title.lower().replace("_", "-").replace(" ", "-"),
            "category": "bsod",
            "title": title,
            "codes": codes,
            "severity": severity,
            "plain": plain,
            "meaning": meaning,
            "causes": list(causes),
            "fixes": fixed,
            "keywords": list(keywords),
            "tags": list(tags),
        }
    )


def build() -> list[dict]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import bsod_a
    import bsod_b
    import bsod_c

    for module in (bsod_a, bsod_b, bsod_c):
        module.build(add)
    return ENTRIES


def main() -> int:
    entries = build()

    ids = [e["id"] for e in entries]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        print(f"存在重复 id: {duplicates}", file=sys.stderr)
        return 1

    # 自检：大白话不能为空、不能太长
    for entry in entries:
        if not entry["plain"]:
            print(f"缺失大白话: {entry['id']}", file=sys.stderr)
            return 1
        if len(entry["plain"]) > 42:
            print(f"大白话过长({len(entry['plain'])}): {entry['id']}", file=sys.stderr)
        if not entry["causes"] or not entry["fixes"]:
            print(f"原因或步骤为空: {entry['id']}", file=sys.stderr)
            return 1

    payload = {"version": 1, "entries": entries}
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入 {TARGET}")
    print(f"条目数: {len(entries)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

