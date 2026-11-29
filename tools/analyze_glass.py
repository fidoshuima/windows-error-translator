"""用像素数据证明「背景透过玻璃看得见」。

作者: fidoshuima

为什么要这个
------------
「液态玻璃像不像」是视觉判断，但「背景有没有透过来」是**可以量化的**：

  同一块面板区域，分别在有背景 / 无背景两种状态下截图，
  如果玻璃是透的，两张图在该区域的像素应该明显不同，且各自有纹理（方差高）；
  如果玻璃是磨砂不透的，两张图在那块区域会几乎一样，且像素接近单调（方差低）。

这就把"我觉得像磨砂"变成了一个数字。
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

from PIL import Image, ImageChops, ImageStat  # noqa: E402


def stats(image: Image.Image) -> dict:
    stat = ImageStat.Stat(image.convert("RGB"))
    mean = sum(stat.mean) / 3
    std = sum(stat.stddev) / 3
    return {"mean": mean, "std": std}


def diff(a: Image.Image, b: Image.Image) -> float:
    diff_img = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
    return sum(ImageStat.Stat(diff_img).mean) / 3


def main() -> int:
    if len(sys.argv) < 3:
        print("用法: analyze_glass.py <有背景.png> <无背景.png>")
        return 1

    on = Image.open(sys.argv[1])
    off = Image.open(sys.argv[2])
    if on.size != off.size:
        print(f"尺寸不一致: {on.size} vs {off.size}")
        return 1

    width, height = on.size
    scale = width / 1280.0  # 截图按 1280 宽设计

    def box(x, y, w, h):
        return (
            round(x * scale),
            round(y * scale),
            round((x + w) * scale),
            round((y + h) * scale),
        )

    # 区域选取（对应 1280×900 布局）
    regions = {
        "侧栏空白处": box(30, 430, 180, 120),
        "主面板顶部空白": box(700, 40, 300, 70),
        "输入框内部空白": box(320, 300, 300, 60),
        "整块侧栏": box(12, 12, 264, 876),
        "整个主面板": box(288, 12, 980, 876),
    }

    print(f"{'区域':<16}{'有背景方差':>11}{'无背景方差':>11}{'差异':>9}  判定")
    print("-" * 64)
    verdicts = []
    for name, region in regions.items():
        a = on.crop(region)
        b = off.crop(region)
        sa, sb = stats(a), stats(b)
        d = diff(a, b)
        # 判定：透过来的背景会同时拉高方差和两图差异
        visible = sa["std"] > sb["std"] + 2.0 and d > 3.0
        verdicts.append(visible)
        print(
            f"{name:<16}{sa['std']:>11.1f}{sb['std']:>11.1f}{d:>9.1f}  "
            f"{'背景可见' if visible else '背景被挡住'}"
        )

    print()
    passed = sum(1 for v in verdicts[:3] if v)
    print(f"主要判据（前 3 个纯背景区域）: {passed}/3 透光")
    if passed >= 2:
        print("结论: 玻璃是透的，背景能看见 → 不是磨砂")
        return 0
    print("结论: 玻璃太实，背景被糊住了 → 仍然像磨砂")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
