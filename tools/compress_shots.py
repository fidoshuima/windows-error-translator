"""压缩 docs/ 里的截图，减小仓库体积。

作者: fidoshuima

README 里的截图原本是 1.5 倍缩放的 PNG，单张 1.8MB，四张就 7MB。
转成宽度 1600 的 JPEG（质量 86）后约 200-400KB，肉眼看不出差别，
但仓库 clone 和 GitHub 页面加载都快很多。
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
TARGET_WIDTH = 1600
QUALITY = 86


def main() -> int:
    sources = sorted(DOCS.glob("*.png"))
    if not sources:
        print("没有需要压缩的 PNG")
        return 0

    total_before = total_after = 0
    for src in sources:
        before = src.stat().st_size
        image = Image.open(src).convert("RGB")
        if image.width > TARGET_WIDTH:
            height = round(image.height * TARGET_WIDTH / image.width)
            image = image.resize((TARGET_WIDTH, height), Image.LANCZOS)
        dst = src.with_suffix(".jpg")
        image.save(dst, "JPEG", quality=QUALITY, optimize=True, progressive=True)
        after = dst.stat().st_size
        total_before += before
        total_after += after
        print(f"{src.name:28s} {before // 1024:>6} KB -> {dst.name:26s} {after // 1024:>5} KB")
        src.unlink()

    print(f"\n合计 {total_before // 1024} KB -> {total_after // 1024} KB，省了 {100 - total_after * 100 // max(1, total_before)}%")
    print("记得把 README 里的 .png 引用改成 .jpg")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
