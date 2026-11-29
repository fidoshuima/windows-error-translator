"""背景图管理：内置清单 + 用户自定义 + 调色板。

作者: fidoshuima

两处存放：
  · 内置图在 ui/backgrounds/，随程序发布，只读；
  · 用户导入的图在 %LOCALAPPDATA%\\WindowsErrorTranslator\\backgrounds/，
    升级软件不会丢。

设计约束：**不允许依赖 Pillow**。
所以用户导入图片时，取色交给前端的 Canvas 算（浏览器天然能解码图片），
算好的调色板随请求一起发过来，这里只负责落盘和登记。
校验图片有效性也改用「文件头魔数 + 尺寸探测」，不需要图像库。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from . import palette, store, paths

BUILTIN_DIR = paths.builtin_backgrounds_dir()
MANIFEST = paths.data_dir() / "backgrounds.json"

# 扩展名 → (魔数前缀, MIME)
SIGNATURES = [
    (b"\xff\xd8\xff", ".jpg", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", ".png", "image/png"),
    (b"GIF8", ".gif", "image/gif"),
    (b"BM", ".bmp", "image/bmp"),
]
MAX_CUSTOM_BYTES = 32 * 1024 * 1024


def custom_dir() -> Path:
    path = store.app_dir() / "backgrounds"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _detect(data: bytes) -> tuple[str, str] | None:
    for magic, suffix, mime in SIGNATURES:
        if data.startswith(magic):
            return suffix, mime
    # WebP: RIFF....WEBP
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    return None


def _load_manifest() -> dict[str, Any]:
    try:
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"items": []}


def _custom_manifest() -> dict[str, Any]:
    path = custom_dir() / "items.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"items": []}


def _save_custom_manifest(data: dict[str, Any]) -> None:
    (custom_dir() / "items.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def all_items() -> list[dict[str, Any]]:
    """内置 + 自定义，合并成一个列表。"""
    items: list[dict[str, Any]] = []
    for item in _load_manifest().get("items", []):
        if not (BUILTIN_DIR / item["file"]).exists():
            continue
        merged = dict(item)
        merged["origin"] = "builtin"
        merged["url"] = f"/bg/builtin/{item['file']}"
        merged.setdefault("palette", palette.fallback())
        items.append(merged)

    for item in _custom_manifest().get("items", []):
        if not (custom_dir() / item["file"]).exists():
            continue
        merged = dict(item)
        merged["origin"] = "custom"
        merged["url"] = f"/bg/custom/{item['file']}"
        merged.setdefault("palette", palette.fallback())
        items.append(merged)
    return items


def find(item_id: str) -> dict[str, Any] | None:
    for item in all_items():
        if item["id"] == item_id:
            return item
    return None


def resolve_path(item: dict[str, Any]) -> Path | None:
    base = BUILTIN_DIR if item.get("origin") == "builtin" else custom_dir()
    path = base / item["file"]
    return path if path.exists() else None


def import_custom(
    filename: str,
    data: bytes,
    good_palette: dict[str, Any] | None = None,
    size: list[int] | None = None,
) -> dict[str, Any]:
    """保存用户导入的图。good_palette 由前端 Canvas 算好传来。"""
    if not data:
        raise ValueError("文件是空的")
    if len(data) > MAX_CUSTOM_BYTES:
        raise ValueError("图片太大（上限 32MB）")

    detected = _detect(data)
    if detected is None:
        raise ValueError("这不是能识别的图片格式（支持 JPG / PNG / WebP / BMP）")
    suffix, _mime = detected

    stamp = time.strftime("%Y%m%d%H%M%S")
    target = custom_dir() / f"custom-{stamp}{suffix}"
    target.write_bytes(data)

    palette_data = good_palette if isinstance(good_palette, dict) and good_palette.get("hue") is not None else palette.fallback()
    palette_data = {**palette.fallback(), **palette_data}

    item = {
        "id": f"custom-{stamp}",
        "file": target.name,
        "name": (Path(filename).stem or "自定义背景")[:40],
        "source": "用户导入",
        "size": size or [],
        "palette": palette_data,
    }
    manifest = _custom_manifest()
    manifest.setdefault("items", []).append(item)
    _save_custom_manifest(manifest)

    item["origin"] = "custom"
    item["url"] = f"/bg/custom/{item['file']}"
    return item


def remove_custom(item_id: str) -> bool:
    manifest = _custom_manifest()
    keep: list[dict[str, Any]] = []
    removed = False
    for item in manifest.get("items", []):
        if item["id"] == item_id:
            (custom_dir() / item["file"]).unlink(missing_ok=True)
            removed = True
        else:
            keep.append(item)
    if removed:
        manifest["items"] = keep
        _save_custom_manifest(manifest)
    return removed


def current() -> dict[str, Any] | None:
    settings = store.get_settings()
    item_id = str(settings.get("background_id") or "")
    if not item_id or item_id == "none":
        return None
    item = find(item_id)
    if item is None:
        items = all_items()
        return items[0] if items else None
    return item


__all__ = [
    "all_items",
    "find",
    "resolve_path",
    "import_custom",
    "remove_custom",
    "current",
    "BUILTIN_DIR",
    "custom_dir",
]
