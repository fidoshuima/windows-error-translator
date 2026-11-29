"""沿竖直方向逐行扫描截图亮度，定位"哪一条带子暗"。

作者: fidoshuima

用途：界面里某块区域发暗时，肉眼看不出是哪个元素造成的。
这个脚本按行取样平均亮度，输出一条剖面，暗带的位置直接可读。
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

from PIL import Image  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: profile_luma.py <截图.png> [x起点] [x终点] [y起点] [y终点]")
        return 1
    path = Path(sys.argv[1])
    x0 = int(sys.argv[2]) if len(sys.argv) > 2 else 320
    x1 = int(sys.argv[3]) if len(sys.argv) > 3 else 1240
    y0 = int(sys.argv[4]) if len(sys.argv) > 4 else 300
    y1 = int(sys.argv[5]) if len(sys.argv) > 5 else 580

    image = Image.open(path).convert("RGB")
    scale = image.size[0] / 1280.0
    px = image.load()
    X0, X1 = round(x0 * scale), round(x1 * scale)
    Y0, Y1 = round(y0 * scale), round(y1 * scale)
    step = max(1, round(2 * scale))

    print(f"== 竖直亮度剖面  x:{x0}-{x1}  y:{y0}-{y1} ==")
    print(f"{'y':>5}  {'亮度':>5}  条形")
    prev = None
    for y in range(Y0, Y1, step):
        total = 0.0
        count = 0
        for x in range(X0, X1, max(1, round(8 * scale))):
            r, g, b = px[x, y]
            total += 0.299 * r + 0.587 * g + 0.114 * b
            count += 1
        lum = total / max(1, count)
        bar = "#" * int(lum / 5)
        flag = ""
        if prev is not None and abs(lum - prev) > 22:
            flag = "  <<< 跳变"
        prev = lum
        print(f"{round(y / scale):>5}  {lum:>5.0f}  {bar}{flag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
