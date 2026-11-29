"""按区域测量界面截图的明暗，用来判断"浅色主题到底浅不浅"。

作者: fidoshuima

为什么需要：用户说"浅色主题不好看，输入框也应该是浅的"。
这是可以量化的——所谓"浅色主题"，面板区域的平均亮度就该是亮的。
这个脚本按布局坐标取样，输出每个区域的 RGB 均值和相对亮度。
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

from PIL import Image, ImageStat  # noqa: E402

# 1280×900 布局下的取样区域（x, y, w, h）与说明
REGIONS = [
    ("侧栏中部空白", 30, 420, 180, 110),
    ("主面板右上空白", 940, 46, 260, 60),
    ("输入框内部", 330, 300, 420, 70),
    ("输入框下方工具条", 330, 430, 420, 40),
    ("主面板标题区", 330, 150, 500, 90),
    ("整块输入卡", 300, 275, 620, 190),
    ("整块侧栏", 12, 12, 264, 876),
    ("整个主面板", 288, 12, 980, 876),
    ("窗体外背景缝隙", 276, 400, 10, 200),
]


def luma(rgb: tuple[float, float, float]) -> float:
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: check_theme.py <截图.png> [标签]")
        return 1
    path = Path(sys.argv[1])
    label = sys.argv[2] if len(sys.argv) > 2 else path.name
    image = Image.open(path).convert("RGB")
    scale = image.size[0] / 1280.0

    print(f"== {label}  {image.size[0]}x{image.size[1]} ==")
    print(f"{'区域':<18}{'平均RGB':<20}{'亮度':>6}{'方差':>7}")
    print("-" * 55)
    results = {}
    for name, x, y, w, h in REGIONS:
        box = (
            round(x * scale),
            round(y * scale),
            round((x + w) * scale),
            round((y + h) * scale),
        )
        crop = image.crop(box)
        stat = ImageStat.Stat(crop)
        mean = tuple(stat.mean)
        std = sum(stat.stddev) / 3
        lum = luma(mean)
        results[name] = lum
        print(f"{name:<18}{str(tuple(round(v) for v in mean)):<20}{lum:>6.0f}{std:>7.1f}")

    print()
    # 判定：浅色主题里，面板区域的平均亮度至少要像"浅灰白"
    checks = [
        ("整块侧栏", 170, "浅色主题下面板应偏亮"),
        ("整个主面板", 170, "同上"),
        ("输入框内部", 175, "输入框必须看起来是浅色的"),
    ]
    failed = 0
    for name, threshold, why in checks:
        value = results.get(name, 0)
        ok = value >= threshold
        if not ok:
            failed += 1
        print(f"{'PASS' if ok else 'FAIL'} {name} 亮度 {value:.0f} / 期望 ≥{threshold}  ({why})")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
