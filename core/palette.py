"""从背景图自动推导配色。

作者: fidoshuima

为什么需要这个模块
------------------
用户换一张背景图，界面主色就该跟着变，而不是永远一个蓝。但「跟着变」不能
简单取平均色——游戏原画往往大面积纯黑加深色渐变，平均色永远是一坨灰。

三部法：

1. **取色相，不取颜色**。只统计有彩度的像素，按饱和度加权做圆均值
   （circular mean，用 sin/cos 而不是算术平均，否则 350° 和 10° 会算出 180°）。
   得到的是"这张图的主色相"，稳定且不受明暗影响。

2. **锁死明度和饱和度**。拿到的色相分别代入两套固定参数：
   浅色主题 L=40%（深色文字配浅背景）、深色主题 L=74%（亮色文字配深背景）。
   无论原图多亮多暗，主色都能保证文字对比度达标。
   换句话说：**跟着背景变的是色相，不是可读性。**

3. **蒙层强度按图算**。图片本身亮，就压更深的黑；图片暗，就加更少的白。
   让叠加后的底色落在固定亮度区间，玻璃面板上的文字才始终清楚。

工程约束
--------
本软件承诺零第三方依赖，所以这里 **不用 Pillow**。
Pillow 只在开发期（tools/ 里的脚本）用来预处理内置图；
运行时如果要给新图取色，由前端的 Canvas 算（见 ui/app.js 的 computePalette），
算完把结果发回来。这个模块保留 PIL 分支只是为了开发期方便复用同一套算法，
没有 PIL 就自动退回默认配色，绝不抛异常。
"""

from __future__ import annotations

import colorsys
import math
from pathlib import Path

try:  # 只有开发环境会装上，生产环境走浏览器取色
    from PIL import Image  # type: ignore

    HAVE_PIL = True
except Exception:  # noqa: BLE001
    Image = None  # type: ignore
    HAVE_PIL = False

DEFAULT_HUE = 217.0  # 图片几乎没有彩色时，回落到 Google 蓝

# 两套固定参数：色相随图变，饱和度和明度锁定
LIGHT_HUE_SAT, LIGHT_HUE_LIGHT = 0.56, 0.40
DARK_HUE_SAT, DARK_HUE_LIGHT = 0.62, 0.74
VIVID_SAT, VIVID_LIGHT = 0.46, 0.64

# 蒙层叠加后的目标背景亮度（0-255）
TARGET_DARK_LUMA = 38.0
TARGET_LIGHT_LUMA = 234.0


def _hex(h: float, s: float, l: float) -> str:
    r, g, b = colorsys.hls_to_rgb((h % 360) / 360.0, max(0.0, min(1.0, l)), max(0.0, min(1.0, s)))
    return "#%02X%02X%02X" % (round(r * 255), round(g * 255), round(b * 255))


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def build(hue: float, luma: float, colored: bool = True) -> dict:
    """给定色相和图片亮度，产出一整套可用配色。前端 JS 里有完全同构的实现。"""
    hue = hue % 360.0
    if luma <= 1.0:
        scrim_dark = 0.18
    else:
        scrim_dark = _clamp(1.0 - TARGET_DARK_LUMA / luma, 0.18, 0.86)
    if luma >= 254.0:
        scrim_light = 0.25
    else:
        scrim_light = _clamp((TARGET_LIGHT_LUMA - luma) / (255.0 - luma), 0.25, 0.94)

    return {
        "hue": round(hue, 1),
        "colored": colored,
        "luminance": round(luma, 1),
        "primary_light": _hex(hue, LIGHT_HUE_SAT, LIGHT_HUE_LIGHT),
        "primary_dark": _hex(hue, DARK_HUE_SAT, DARK_HUE_LIGHT),
        "vivid": _hex(hue, VIVID_SAT, VIVID_LIGHT),
        "vivid_soft": _hex(hue, 0.40, 0.80),
        "scrim_light": round(scrim_light, 3),
        "scrim_dark": round(scrim_dark, 3),
    }


def analyze(path: str | Path, sample_width: int = 220) -> dict:
    """分析一张背景图（需要 Pillow，仅开发期使用）。"""
    if not HAVE_PIL:
        return fallback()
    try:
        image = Image.open(path).convert("RGB")
    except Exception:  # noqa: BLE001 - 图坏了也要给出可用的默认值
        return fallback()

    width, height = image.size
    if width <= 0 or height <= 0:
        return fallback()

    sample_height = max(1, round(sample_width * height / width))
    pixels = list(image.resize((sample_width, sample_height), Image.BILINEAR).getdata())

    sum_sin = sum_cos = weight_total = 0.0
    lumas: list[float] = []
    for r, g, b in pixels:
        hue, lightness, saturation = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
        lumas.append(0.299 * r + 0.587 * g + 0.114 * b)
        if saturation < 0.15 or lightness < 0.12 or lightness > 0.96:
            continue
        weight = saturation * (1.0 - abs(lightness - 0.55))
        if weight <= 0:
            continue
        angle = hue * 2.0 * math.pi
        sum_sin += math.sin(angle) * weight
        sum_cos += math.cos(angle) * weight
        weight_total += weight

    if weight_total > len(pixels) * 0.004 and (abs(sum_sin) + abs(sum_cos)) > 1e-6:
        hue = (math.degrees(math.atan2(sum_sin, sum_cos)) + 360.0) % 360.0
        colored = True
    else:
        hue = DEFAULT_HUE
        colored = False

    lumas.sort()
    luma = lumas[len(lumas) // 2] if lumas else 0.0
    return build(hue, luma, colored)


def fallback() -> dict:
    return build(DEFAULT_HUE, 40.0, False)


def ensure_palettes(manifest: dict, base_dir: Path) -> dict:
    """给 manifest 里缺 palette 的条目补上（仅开发环境有效）。"""
    changed = False
    for item in manifest.get("items", []):
        if item.get("palette", {}).get("hue") is not None:
            continue
        path = base_dir / item["file"]
        if path.exists():
            item["palette"] = analyze(path)
            changed = True
    if changed:
        manifest["_dirty"] = True
    return manifest


__all__ = ["analyze", "build", "fallback", "ensure_palettes", "HAVE_PIL", "DEFAULT_HUE"]
