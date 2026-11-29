"""内置背景图抓取与筛选。

作者: fidoshuima

做的事：
  1. 用必应图片的 async 接口拿直链（该接口不需要 JS 渲染）；
  2. 逐个下载，用 Pillow 验证「能打开、分辨率够、是横版、不是动图」；
  3. 通过的挪进 ui/backgrounds/，同时记录来源，写进 manifest。

注意：这里只按关键词抓取公开图片，无法判断图片内容是否与关键词完全一致。
最终以用户在设置页里看到的效果为准，随时可以换。
"""

from __future__ import annotations

import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

from PIL import Image  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "ui" / "backgrounds"
STAGE = ROOT / ".bg_stage"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

QUERIES = [
    ("wzry-shuangyueyin", "王者荣耀 霜月吟 壁纸", 4),
    ("anime-genshin", "原神 壁纸 4K 横版", 3),
    ("anime-starrail", "崩坏星穹铁道 壁纸 4K", 3),
    ("anime-arknights", "明日方舟 壁纸 高清", 3),
]

MIN_W, MIN_H = 1280, 700
MIN_RATIO, MAX_RATIO = 1.30, 2.30
MAX_BYTES = 12 * 1024 * 1024


def bing_image_urls(query: str, count: int = 35) -> list[str]:
    url = (
        "https://cn.bing.com/images/async?q="
        + urllib.parse.quote(query)
        + f"&first=1&count={count}&mkt=zh-CN"
    )
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": "https://cn.bing.com/images/search",
        },
    )
    with urllib.request.urlopen(req, timeout=25) as response:
        html = response.read().decode("utf-8", errors="replace")
    found = re.findall(r"murl&quot;:&quot;(.*?)&quot;", html)
    if not found:
        found = re.findall(r'"murl":"(.*?)"', html)
    cleaned = []
    seen = set()
    for raw in found:
        link = raw.replace("\\/", "/")
        if not re.search(r"\.(jpg|jpeg|png|webp)(\?|$)", link, re.I):
            continue
        # 排除缩略图/图标类小图
        if re.search(r"thumb|icon|logo|avatar|sprite|\d{2,3}x\d{2,3}", link, re.I):
            continue
        if link in seen:
            continue
        seen.add(link)
        cleaned.append(link)
    return cleaned


def try_download(link: str) -> tuple[bytes, Image.Image] | None:
    try:
        req = urllib.request.Request(
            link, headers={"User-Agent": UA, "Accept": "image/*", "Referer": "https://cn.bing.com/"}
        )
        with urllib.request.urlopen(req, timeout=20) as response:
            data = response.read(MAX_BYTES + 1)
    except Exception:  # noqa: BLE001 - 单张失败不影响整体
        return None
    if not data or len(data) > MAX_BYTES:
        return None
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception:  # noqa: BLE001
        return None
    if getattr(image, "n_frames", 1) > 1:
        return None  # 动图不适合当背景
    width, height = image.size
    if width < MIN_W or height < MIN_H:
        return None
    ratio = width / height
    if not (MIN_RATIO <= ratio <= MAX_RATIO):
        return None
    return data, image


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    STAGE.mkdir(parents=True, exist_ok=True)
    manifest_path = ROOT / "data" / "backgrounds.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"items": []}
    existing = {item["id"] for item in manifest["items"]}

    accepted = 0
    for slug, query, need in QUERIES:
        if slug in existing:
            print(f"跳过已存在: {slug}")
            continue
        print(f"\n搜索: {query}")
        links = bing_image_urls(query)
        print(f"  候选 {len(links)} 个")
        got = 0
        for index, link in enumerate(links):
            if got >= need:
                break
            outcome = try_download(link)
            if outcome is None:
                continue
            data, image = outcome
            name = f"{slug}-{got + 1}.jpg"
            target = OUT_DIR / name
            # 统一转成 JPEG，控制体积，长边压到 2560 足够当背景
            converted = image.convert("RGB")
            if max(converted.size) > 2560:
                converted.thumbnail((2560, 2560), Image.LANCZOS)
            converted.save(target, "JPEG", quality=88, optimize=True, progressive=True)
            size_kb = target.stat().st_size // 1024
            manifest["items"].append(
                {
                    "id": f"{slug}-{got + 1}",
                    "file": name,
                    "name": query.split()[0] + f" · 内置 {got + 1}",
                    "source": link,
                    "size": list(converted.size),
                }
            )
            print(f"  采纳 {name}  {converted.size[0]}x{converted.size[1]}  {size_kb}KB")
            got += 1
            accepted += 1
            time.sleep(0.3)
        if got == 0:
            print("  没有符合要求的图片")

    manifest["items"].sort(key=lambda item: item["id"])
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n本次采纳 {accepted} 张，manifest 共 {len(manifest['items'])} 条")
    try:
        STAGE.rmdir()
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
