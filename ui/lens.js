/* ============================================================================
   把液态玻璃的折射"烘焙"成静态图
   作者: fidoshuima · MIT License

   为什么要烘焙
   ------------
   真折射靠 `backdrop-filter: url(#svg滤镜)`，浏览器每帧都要重新采样一次背后的
   画面并跑一遍 feDisplacementMap。侧栏 + 主面板接近满屏，在核显上直接卡死。

   但这个软件的背景是**一张静态图**，面板位置和尺寸也**固定不动**——
   也就是说"折射后的画面"根本不会变。既然如此，算一次就够了：
   用 Canvas 按圆角矩形的有符号距离场做一次位移采样，把结果存成图片，
   之后面板直接显示这张图。**运行期零成本**，效果和实时折射一致。

   代价：窗口尺寸变化、换背景图、切换主题时要用重新算一次（几十毫秒，可接受）。
   ========================================================================== */

(function (global) {
  'use strict';

  const DEFAULTS = {
    band: 34,        // 折射带宽度（px），越大边缘越"厚"
    strength: 2.2,   // 最大位移量（px）
    falloff: 2.6,    // 位移随距离衰减的指数，越大越集中在边缘
    specular: 0.42,  // 边缘高光强度 0~1
    shade: 0.10,     // 边缘内侧压暗，用来出"厚度感"
    maxPixels: 2.4e6 // 单块面板的像素上限，超出就降采样
  };

  let bgImage = null;
  let bgUrl = '';
  const cache = new WeakMap();  // el → { key, url }

  /** 圆角矩形的有符号距离场，内部为负。 */
  function sdfRoundedRect(px, py, w, h, r) {
    const hw = w / 2;
    const hh = h / 2;
    const qx = Math.abs(px - hw) - (hw - r);
    const qy = Math.abs(py - hh) - (hh - r);
    const outside = Math.hypot(Math.max(qx, 0), Math.max(qy, 0));
    return Math.min(Math.max(qx, qy), 0) + outside - r;
  }

  /** 读 CSS 变量里的颜色，解析成 [r,g,b,a]。 */
  function readColor(value, fallback) {
    const m = /rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,\s/]+([\d.]+))?\s*\)/.exec(value || '');
    if (!m) return fallback;
    return [ +m[1], +m[2], +m[3], m[4] === undefined ? 1 : +m[4] ];
  }

  /** 按 background-size: cover 的规则，算出图片在视口中的绘制矩形。 */
  function coverRect(vw, vh, iw, ih) {
    const scale = Math.max(vw / iw, vh / ih);
    const dw = iw * scale;
    const dh = ih * scale;
    return { x: (vw - dw) / 2, y: (vh - dh) / 2, w: dw, h: dh, scale };
  }

  /** 确保背景图已加载；换图时重新加载并清空缓存。 */
  function ensureImage(url) {
    if (!url) return Promise.resolve(null);
    if (url === bgUrl && bgImage && bgImage.complete) return Promise.resolve(bgImage);
    return new Promise((resolve) => {
      const img = new Image();
      img.onload = () => { bgImage = img; bgUrl = url; resolve(img); };
      img.onerror = () => resolve(null);
      img.src = url;
    });
  }

  /**
   * 给一个元素烘焙玻璃背景。
   * @param {HTMLElement} el 目标元素
   * @param {object} opts 覆盖 DEFAULTS
   * @returns {string|null} 成功时返回 dataURL，并已写入元素样式
   */
  function bake(el, opts) {
    if (!el || !bgImage) return null;
    const o = Object.assign({}, DEFAULTS, opts || {});
    const root = document.documentElement;

    const rect = el.getBoundingClientRect();
    const w = Math.round(rect.width);
    const h = Math.round(rect.height);
    if (w <= 8 || h <= 8) return null;

    const style = getComputedStyle(el);
    let radius = parseFloat(style.borderTopLeftRadius) || 0;
    radius = Math.min(radius, Math.min(w, h) / 2);

    // 缓存键：尺寸/圆角/主题/背景/折射参数任一变化都要重算
    const key = [w, h, radius, bgUrl, root.dataset.theme, o.band, o.strength, o.falloff, o.specular, o.shade].join('|');
    const hit = cache.get(el);
    if (hit && hit.key === key) return hit.url;

    // 像素预算：按比例降采样，避免大面板在弱机上算太久
    let scale = Math.min(window.devicePixelRatio || 1, 2);
    while (w * scale * h * scale > o.maxPixels) scale *= 0.8;
    const W = Math.max(4, Math.round(w * scale));
    const H = Math.max(4, Math.round(h * scale));

    const canvas = document.createElement('canvas');
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    if (!ctx) return null;

    // ---- 1) 先铺背景图对应的那块区域
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const cover = coverRect(vw, vh, bgImage.naturalWidth, bgImage.naturalHeight);
    const sx = (rect.left - cover.x) / cover.scale;
    const sy = (rect.top - cover.y) / cover.scale;
    const sw = w / cover.scale;
    const sh = h / cover.scale;

    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, W, H);
    try {
      ctx.drawImage(bgImage, sx, sy, sw, sh, 0, 0, W, H);
    } catch {
      return null;
    }

    // ---- 2) 叠上页面蒙层，得到"面板背后真实看到的样子"
    const scrim = readColor(getComputedStyle(root).getPropertyValue('--scrim-color'), null);
    if (scrim) {
      ctx.fillStyle = `rgba(${scrim[0]},${scrim[1]},${scrim[2]},${scrim[3]})`;
      ctx.fillRect(0, 0, W, H);
    }

    // ---- 3) 按 SDF 做一次位移采样（只处理边缘带）
    const bandPx = o.band * scale;
    const src = ctx.getImageData(0, 0, W, H);
    const s = src.data;
    const out = ctx.createImageData(W, H);
    const d = out.data;
    d.set(s);  // 先原样拷贝，边缘带再覆盖

    const strengthPx = o.strength * scale;
    const rPx = radius * scale;
    // 只在可能受影响的区域里循环，省掉大块空白
    const x0 = 0;
    const x1 = W;
    const y0 = 0;
    const y1 = H;

    for (let y = y0; y < y1; y++) {
      for (let x = x0; x < x1; x++) {
        const dist = sdfRoundedRect(x + 0.5, y + 0.5, W, H, rPx);
        if (dist <= -bandPx) continue;  // 内部：保持原样

        const t = Math.min(1, Math.max(0, -dist / bandPx));  // 0=带内边界, 1=边缘
        // 位移：越靠边，采样点越往中心收，视觉上就是边缘放大
        const pull = strengthPx * Math.pow(t, o.falloff);

        // 用有限差分求外法线
        const e = 1.0;
        const gx = (sdfRoundedRect(x + 0.5 + e, y + 0.5, W, H, rPx) - sdfRoundedRect(x + 0.5 - e, y + 0.5, W, H, rPx)) / (2 * e);
        const gy = (sdfRoundedRect(x + 0.5, y + 0.5 + e, W, H, rPx) - sdfRoundedRect(x + 0.5, y + 0.5 - e, W, H, rPx)) / (2 * e);
        const len = Math.hypot(gx, gy) || 1;

        const px = Math.round(x - (gx / len) * pull);
        const py = Math.round(y - (gy / len) * pull);
        const ci = ((Math.min(H - 1, Math.max(0, py)) * W) + Math.min(W - 1, Math.max(0, px))) * 4;
        const di = (y * W + x) * 4;

        let r = s[ci];
        let g = s[ci + 1];
        let b = s[ci + 2];

        // 边缘压暗一点，出厚度感
        if (o.shade > 0) {
          const k = 1 - o.shade * Math.pow(t, 1.5);
          r *= k; g *= k; b *= k;
        }
        // 最外圈加一道高光，模拟玻璃棱边的反光
        if (o.specular > 0 && t > 0.86) {
          const sp = (t - 0.86) / 0.14 * o.specular;
          r += (255 - r) * sp;
          g += (255 - g) * sp;
          b += (255 - b) * sp;
        }

        d[di] = r;
        d[di + 1] = g;
        d[di + 2] = b;
        d[di + 3] = 255;
      }
    }

    ctx.putImageData(out, 0, 0);
    const url = canvas.toDataURL('image/webp', 0.92);
    cache.set(el, { key, url });
    return url;
  }

  /** 给所有指定选择器烘焙，并把结果写成 CSS 变量。 */
  function bakeAll(targets, bgUrlValue) {
    return ensureImage(bgUrlValue).then((img) => {
      if (!img) return false;
      for (const [selector, opts, cssVar] of targets) {
        document.querySelectorAll(selector).forEach((el) => {
          const url = bake(el, opts);
          if (url && cssVar) el.style.setProperty(cssVar, `url("${url}")`);
        });
      }
      return true;
    });
  }

  function forget(el) {
    cache.delete(el);
    el.style.removeProperty('--lens-bg');
  }

  global.WetLens = { bake, bakeAll, forget, DEFAULTS };
})(window);
