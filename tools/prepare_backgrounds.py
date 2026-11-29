"""整理背景图：查重、入库用户图、生成调色板。

作者: fidoshuima
"""

from __future__ import annotations

import hashlib
import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.palette import analyze  # noqa: E402

BG_DIR = ROOT / "ui" / "backgrounds"
MANIFEST = ROOT / "data" / "backgrounds.json"


def dedupe() -> list[str]:
    seen: dict[str, str] = {}
    removed: list[str] = []
    for path in sorted(BG_DIR.glob("*.jpg")):
        digest = hashlib.md5(Image.open(path).convert("L").resize((32, 32)).tobytes()).hexdigest()
        if digest in seen:
            removed.append(path.name)
            print(f"  重复: {path.name} == {seen[digest]}，删除")
            path.unlink()
        else:
            seen[digest] = path.name
    return removed


def import_user_image() -> None:
    source = Path(r"D:\111.jpg")
    if not source.exists():
        print("  用户图不存在，跳过")
        return
    image = Image.open(source).convert("RGB")
    if max(image.size) > 2560:
        image.thumbnail((2560, 2560), Image.LANCZOS)
    target = BG_DIR / "user-sunquan.jpg"
    image.save(target, "JPEG", quality=90, optimize=True, progressive=True)
    print(f"  入库孙权图: {image.size[0]}x{image.size[1]}  {target.stat().st_size // 1024}KB")


def main() -> int:
    BG_DIR.mkdir(parents=True, exist_ok=True)
    print("== 查重 ==")
    dedupe()

    print("\n== 导入用户图 ==")
    import_user_image()

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    items = [item for item in manifest["items"] if (BG_DIR / item["file"]).exists()]

    # 用户图放最前，并标记默认
    user = {
        "id": "user-sunquan",
        "file": "user-sunquan.jpg",
        "name": "孙权 · 我的图",
        "source": r"D:\111.jpg",
        "is_default": True,
    }
    items = [item for item in items if item["id"] != "user-sunquan"]
    items.insert(0, user)

    print("\n== 提取调色板 ==")
    for item in items:
        path = BG_DIR / item["file"]
        item.pop("palette", None)
        palette = analyze(path)
        item["palette"] = palette
        if "size" not in item:
            item["size"] = list(Image.open(path).size)
        print(
            f"  {item['id']:26s} 色相{palette['hue']:5.0f}° "
            f"亮度{palette['luminance']:5.0f} "
            f"浅色主色{palette['primary_light']} 深色主色{palette['primary_dark']} "
            f"蒙层 light {palette['scrim_light']:.2f}/dark {palette['scrim_dark']:.2f}"
        )

    manifest["items"] = items
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n完成，共 {len(items)} 张背景图")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
