"""生成 exe 用的应用图标（ui/favicon.ico）。

作者: fidoshuima

为什么单独做：PyInstaller 只能吃 .ico/.icns，而我们的图标是 SVG。
这个脚本用 Pillow 按同样的设计画一遍（圆角方块 + 翻译符号），
输出多尺寸 ico。开发期跑一次即可，产物提交进仓库。
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

from PIL import Image, ImageDraw  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "ui" / "favicon.ico"

# 设计取自 ui/favicon.svg：#4285F4 → #1967D2 渐变，深色背景，浅色字形
BG_TOP = (66, 133, 244)
BG_BOTTOM = (25, 103, 210)
GLYPH = (255, 255, 255)
GLYPH_SOFT = (138, 180, 248)


def rounded_gradient(size: int, radius_ratio: float = 0.22) -> Image.Image:
    """画一个带圆角的对角线渐变方块。"""
    scale = 4
    big = size * scale
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))

    # 渐变底
    grad = Image.new("RGB", (big, big))
    px = grad.load()
    for y in range(big):
        for x in range(big):
            t = (x + y) / (2 * big - 2)
            px[x, y] = (
                round(BG_TOP[0] + (BG_BOTTOM[0] - BG_TOP[0]) * t),
                round(BG_TOP[1] + (BG_BOTTOM[1] - BG_TOP[1]) * t),
                round(BG_TOP[2] + (BG_BOTTOM[2] - BG_TOP[2]) * t),
            )

    # 圆角遮罩
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, big - 1, big - 1], radius=int(big * radius_ratio), fill=255
    )
    img.paste(grad, (0, 0), mask)
    return img.resize((size, size), Image.LANCZOS)


def draw_glyph(img: Image.Image) -> Image.Image:
    """在方块上画「文 → A」的翻译符号，与 SVG 版一致。"""
    size = img.size[0]
    scale = 4
    big = img.resize((size * scale, size * scale), Image.LANCZOS)
    draw = ImageDraw.Draw(big)
    u = big.size[0] / 32.0  # 以 32 单位画布为基准

    w = max(2, round(1.9 * u))
    # 左侧「文」的横线
    draw.line([(9 * u, 11.5 * u), (15.2 * u, 11.5 * u)], fill=GLYPH, width=w)
    # 竖线
    draw.line([(12.2 * u, 11.5 * u), (12.2 * u, 13.1 * u)], fill=GLYPH, width=w)
    # 撇
    draw.line([(12.2 * u, 13.1 * u), (8 * u, 20 * u)], fill=GLYPH, width=w)
    # 右侧「A」
    draw.line([(17.4 * u, 23 * u), (20.8 * u, 14.6 * u)], fill=GLYPH, width=w)
    draw.line([(20.8 * u, 14.6 * u), (24.2 * u, 23 * u)], fill=GLYPH, width=w)
    draw.line([(18.9 * u, 20.1 * u), (22.7 * u, 20.1 * u)], fill=GLYPH_SOFT, width=w)

    return big.resize((size, size), Image.LANCZOS)


def main() -> int:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    frames = []
    for size in sizes:
        base = rounded_gradient(size)
        frames.append(draw_glyph(base))

    # 以 256 为主图，其余作为 ico 的多尺寸帧
    main = frames[-1]
    main.save(
        OUT,
        format="ICO",
        sizes=[(s, s) for s in sizes],
        append_images=frames[:-1],
    )
    print(f"已生成 {OUT}  {OUT.stat().st_size // 1024} KB  尺寸: {sizes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
