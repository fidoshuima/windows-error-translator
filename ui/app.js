/* ============================================================================
   Windows报错人话翻译器 — 前端逻辑
   作者: fidoshuima · MIT License

   纯原生 JS，无框架、无构建步骤。整个文件只有一件事要保证：
   后端给什么，界面就忠实呈现什么——不擅自补内容，不隐藏失败。
   ========================================================================== */

(() => {
  'use strict';

  /* ---------------------------------------------------------------- 小工具 */
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const esc = (value) =>
    String(value ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');

  const icon = (name, cls = 'ic') => `<svg class="${cls}"><use href="#i-${name}"/></svg>`;

  const SEV_ORDER = { critical: 0, high: 1, medium: 2, low: 3 };
  const SEV_LABEL = { critical: '致命', high: '严重', medium: '中等', low: '轻微' };
  const CAT_LABEL = {
    bsod: '蓝屏', win32: '系统错误', hresult: '组件错误', ntstatus: '内核入口',
    installer: '安装', runtime: '运行库', event: '事件日志', hardware: '硬件',
    appcrash: '应用崩溃', performance: '性能',
    game: '游戏/引擎', gfx: '图形 API', dotnet: '.NET',
    generic: '通用',
  };

  const state = {
    settings: {},
    kbStats: {},
    samples: [],
    entries: [],
    system: null,
    lastResult: null,
    busy: false,
    view: 'home',
  };

  /* ---------------------------------------------------------------- toast */
  function toast(message, kind = 'info', ms = 2600) {
    const host = $('#toasts');
    const node = document.createElement('div');
    const iconName = kind === 'ok' ? 'check' : kind === 'err' ? 'alert' : 'info';
    node.className = `toast ${kind}`;
    node.innerHTML = `${icon(iconName)}<span>${esc(message)}</span>`;
    host.appendChild(node);
    setTimeout(() => {
      node.classList.add('out');
      setTimeout(() => node.remove(), 220);
    }, ms);
  }

  async function copyText(text, hint = '已复制到剪贴板') {
    try {
      await navigator.clipboard.writeText(text);
      toast(hint, 'ok', 1600);
      return true;
    } catch {
      const area = document.createElement('textarea');
      area.value = text;
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand('copy');
      area.remove();
      toast(ok ? hint : '复制失败，请手动选择文本', ok ? 'ok' : 'err', 1800);
      return ok;
    }
  }

  const api = {
    async get(path) {
      const res = await fetch(path);
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.ok === false) throw new Error(data.error || `请求失败 (${res.status})`);
      return data;
    },
    async post(path, body) {
      const res = await fetch(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body || {}),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.ok === false) throw new Error(data.error || `请求失败 (${res.status})`);
      return data;
    },
    async upload(file) {
      const res = await fetch('/api/upload', {
        method: 'POST',
        headers: {
          'X-Filename': encodeURIComponent(file.name),
          'X-Use-AI': state.settings.ai_enabled ? '1' : '0',
        },
        body: file,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.ok === false) throw new Error(data.error || `上传失败 (${res.status})`);
      return data;
    },
    async del(path) {
      const res = await fetch(path, { method: 'DELETE' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.ok === false) throw new Error(data.error || `请求失败 (${res.status})`);
      return data;
    },
  };

  /* ---------------------------------------------------------------- 背景与配色 */
  // 设计要点：主色不是随便挑的，而是从背景图里算出来的。
  // 规则是「跟着背景走色相，锁死明度和饱和度」，所以换图之后按钮颜色会变，
  // 但文字对比度不会变得不可读。
  //
  // 这段算法和 core/palette.py 里的是同构的：服务端要零依赖（不能装 Pillow），
  // 所以新图取色在浏览器里用 Canvas 做，算完把结果随上传请求发回后端存起来。

  const BG = { items: [], current: 'none', palette: null, currentUrl: '' };

  const PALETTE_CONST = {
    LIGHT_SAT: 0.56, LIGHT_L: 0.40,
    DARK_SAT: 0.62, DARK_L: 0.74,
    VIVID_SAT: 0.46, VIVID_L: 0.64,
    TARGET_DARK_LUMA: 38, TARGET_LIGHT_LUMA: 234,
    DEFAULT_HUE: 217,
  };

  // 关掉「配色跟随背景」时用的默认调色板（Google 蓝）
  const DEFAULT_PALETTE = {
    hue: 217,
    primary_light: '#0b57d0',
    primary_dark: '#a8c7fa',
    vivid: '#4285f4',
    vivid_soft: '#8ab4f8',
    scrim_light: 0.8,
    scrim_dark: 0.5,
  };

  function hslToHex(h, s, l) {
    const hue = ((h % 360) + 360) % 360 / 360;
    const sat = Math.max(0, Math.min(1, s));
    const lig = Math.max(0, Math.min(1, l));
    let r, g, b;
    if (sat === 0) {
      r = g = b = lig;
    } else {
      const q = lig < 0.5 ? lig * (1 + sat) : lig + sat - lig * sat;
      const p = 2 * lig - q;
      const conv = (t) => {
        let tt = t;
        if (tt < 0) tt += 1;
        if (tt > 1) tt -= 1;
        if (tt < 1 / 6) return p + (q - p) * 6 * tt;
        if (tt < 1 / 2) return q;
        if (tt < 2 / 3) return p + (q - p) * (2 / 3 - tt) * 6;
        return p;
      };
      r = conv(hue + 1 / 3);
      g = conv(hue);
      b = conv(hue - 1 / 3);
    }
    const hex = (v) => Math.round(v * 255).toString(16).padStart(2, '0').toUpperCase();
    return `#${hex(r)}${hex(g)}${hex(b)}`;
  }

  function rgbToHsl(r, g, b) {
    const rr = r / 255, gg = g / 255, bb = b / 255;
    const max = Math.max(rr, gg, bb);
    const min = Math.min(rr, gg, bb);
    const l = (max + min) / 2;
    if (max === min) return [0, l, 0];
    const d = max - min;
    const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    let h;
    if (max === rr) h = ((gg - bb) / d + (gg < bb ? 6 : 0)) / 6;
    else if (max === gg) h = ((bb - rr) / d + 2) / 6;
    else h = ((rr - gg) / d + 4) / 6;
    return [h, l, s];
  }

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  /** 用 Canvas 从一张已解码的图片算调色板（与 palette.py 同构）。 */
  function computePalette(image, sampleWidth = 220) {
    const width = sampleWidth;
    const height = Math.max(1, Math.round(sampleWidth * image.height / image.width));
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(image, 0, 0, width, height);
    let data;
    try {
      data = ctx.getImageData(0, 0, width, height).data;
    } catch {
      return { ...DEFAULT_PALETTE };
    }

    let sumSin = 0, sumCos = 0, weightTotal = 0;
    const lumas = [];
    const total = width * height;

    for (let i = 0; i < data.length; i += 4) {
      const r = data[i], g = data[i + 1], b = data[i + 2], a = data[i + 3];
      if (a < 8) continue;
      lumas.push(0.299 * r + 0.587 * g + 0.114 * b);
      const [h, l, s] = rgbToHsl(r, g, b);
      if (s < 0.15 || l < 0.12 || l > 0.96) continue;
      const weight = s * (1 - Math.abs(l - 0.55));
      if (weight <= 0) continue;
      const angle = h * 2 * Math.PI;
      sumSin += Math.sin(angle) * weight;
      sumCos += Math.cos(angle) * weight;
      weightTotal += weight;
    }

    let hue = PALETTE_CONST.DEFAULT_HUE;
    let colored = false;
    if (weightTotal > total * 0.004 && Math.abs(sumSin) + Math.abs(sumCos) > 1e-6) {
      hue = ((Math.atan2(sumSin, sumCos) * 180 / Math.PI) + 360) % 360;
      colored = true;
    }

    lumas.sort((x, y) => x - y);
    const luma = lumas.length ? lumas[Math.floor(lumas.length / 2)] : 0;

    const scrimDark = luma <= 1 ? 0.18 : clamp(1 - PALETTE_CONST.TARGET_DARK_LUMA / luma, 0.18, 0.86);
    const scrimLight = luma >= 254 ? 0.25 : clamp((PALETTE_CONST.TARGET_LIGHT_LUMA - luma) / (255 - luma), 0.25, 0.94);

    return {
      hue: Number(hue.toFixed(1)),
      colored,
      luminance: Number(luma.toFixed(1)),
      primary_light: hslToHex(hue, PALETTE_CONST.LIGHT_SAT, PALETTE_CONST.LIGHT_L),
      primary_dark: hslToHex(hue, PALETTE_CONST.DARK_SAT, PALETTE_CONST.DARK_L),
      vivid: hslToHex(hue, PALETTE_CONST.VIVID_SAT, PALETTE_CONST.VIVID_L),
      vivid_soft: hslToHex(hue, 0.40, 0.80),
      scrim_light: Number(scrimLight.toFixed(3)),
      scrim_dark: Number(scrimDark.toFixed(3)),
    };
  }

  /** 读取本地图片文件并算出调色板 + 尺寸。 */
  function analyzeImageFile(file) {
    return new Promise((resolve, reject) => {
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        try {
          const result = {
            palette: computePalette(img),
            size: [img.naturalWidth, img.naturalHeight],
          };
          URL.revokeObjectURL(url);
          resolve(result);
        } catch (err) {
          URL.revokeObjectURL(url);
          reject(err);
        }
      };
      img.onerror = () => {
        URL.revokeObjectURL(url);
        reject(new Error('这张图片无法解码，换一张试试'));
      };
      img.src = url;
    });
  }

  function setCssVar(name, value) {
    document.documentElement.style.setProperty(name, value);
  }

  function hexToRgba(hex, alpha) {
    const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || '').trim());
    if (!m) return `rgba(0,0,0,${alpha})`;
    const int = parseInt(m[1], 16);
    return `rgba(${(int >> 16) & 255},${(int >> 8) & 255},${int & 255},${alpha})`;
  }

  function isDarkTheme() {
    return document.documentElement.dataset.theme === 'dark';
  }

  /** 把一套调色板写进 CSS 变量。theme 变化时也要重放一次。 */
  function applyPalette(palette) {
    const dark = isDarkTheme();
    const primary = dark ? palette.primary_dark : palette.primary_light;
    const vivid = palette.vivid || primary;

    setCssVar('--primary', primary);
    setCssVar('--primary-hover', dark ? palette.vivid_soft || primary : palette.primary_light);
    setCssVar('--primary-soft', hexToRgba(primary, dark ? 0.16 : 0.12));
    setCssVar('--primary-container', hexToRgba(primary, dark ? 0.24 : 0.18));
    setCssVar('--on-primary-container', primary);
    setCssVar('--on-primary', dark ? '#062e6f' : '#ffffff');
    setCssVar('--info', primary);
    setCssVar('--info-soft', hexToRgba(primary, dark ? 0.16 : 0.10));

    // 背景色斑也用主色，整体更统一（有背景图时色斑会被隐藏）
    setCssVar('--blob-1', hexToRgba(vivid, dark ? 0.16 : 0.17));
    setCssVar('--blob-2', hexToRgba(palette.vivid_soft || vivid, dark ? 0.10 : 0.12));
    setCssVar('--blob-3', hexToRgba(vivid, dark ? 0.09 : 0.10));
    setCssVar('--blob-4', hexToRgba(palette.vivid_soft || vivid, dark ? 0.10 : 0.11));
  }

  /** 决定用哪套调色板：跟随背景，或回落到默认蓝。 */
  function refreshAccent() {
    const follow = state.settings.accent_follow !== false;
    applyPalette(follow && BG.palette ? BG.palette : DEFAULT_PALETTE);
  }

  /** 蒙层：按图片亮度反解出来的透明度，保证叠完之后的底色够干净。 */
  function applyScrim(palette) {
    if (!palette) {
      setCssVar('--scrim-color', 'transparent');
      setCssVar('--scrim-center', 'transparent');
      return;
    }
    const dark = isDarkTheme();
    const rawBase = dark ? (palette.scrim_dark ?? 0.5) : (palette.scrim_light ?? 0.8);
    const auto = state.settings.bg_auto_scrim !== false;

    // 换成真液态玻璃之后，面板本身已经很透，蒙层就不该再当"遮罩"用，
    // 只需要保证面板之外的大字（标题、副标题、页脚）读得清。
    // 浅色主题必须抬得更高：玻璃下面的画面偏暗时，蒙层不够白会让整片界面发灰，
    // 那就不叫"浅色主题"了。深色主题反过来，压得太白会脏。
    const alpha = dark
      ? clamp(rawBase * 0.82 + 0.06, 0.10, 0.58)
      : clamp(rawBase * 0.78, 0.52, 0.76);
    const finalAlpha = auto ? alpha : alpha * 0.55;

    const tint = dark ? '12, 14, 18' : '248, 250, 253';
    setCssVar('--scrim-color', `rgba(${tint}, ${finalAlpha.toFixed(3)})`);
    // 中央再压一丁点，让标题区比四周干净（幅度很小，不影响看背景）
    setCssVar('--scrim-center', `rgba(${tint}, ${Math.min(0.9, finalAlpha + 0.10).toFixed(3)})`);
  }

  function applyBackgroundState() {
    const enabled = Boolean(BG.current && BG.current !== 'none');
    document.documentElement.dataset.bg = enabled ? 'on' : 'off';
    const photo = $('#bg-photo');
    if (!enabled) {
      setCssVar('--bg-url', 'none');
      setCssVar('--bg-image-opacity', '0');
      applyScrim(null);
      return;
    }
    const item = BG.items.find((x) => x.id === BG.current);
    const url = item ? item.url : (BG.currentUrl || '');
    BG.currentUrl = url;
    setCssVar('--bg-url', url ? `url("${url}")` : 'none');
    const opacity = Math.max(0.2, Math.min(1, (Number(state.settings.bg_opacity) || 100) / 100));
    setCssVar('--bg-image-opacity', String(opacity));
    const blurPx = Number(state.settings.bg_blur) || 0;
    setCssVar('--bg-image-blur', `${blurPx}px`);
    // 模糊为 0 时不生成 filter：全屏元素带 filter 会强制独立合成层，纯亏
    setCssVar('--bg-image-filter', blurPx > 0 ? `blur(${blurPx}px) saturate(108%)` : 'none');
    if (photo) photo.style.backgroundImage = url ? `url("${url}")` : 'none';
    applyScrim(BG.palette);
    scheduleBake();
  }

  async function loadBackgrounds() {
    try {
      const data = await api.get('/api/backgrounds');
      BG.items = data.items || [];
      BG.current = data.current || 'none';
      const item = BG.items.find((x) => x.id === BG.current);
      BG.palette = item ? item.palette : null;
      renderBgGrid();
      applyBackgroundState();
      renderPaletteHint();
    } catch (err) {
      console.warn('背景列表读取失败', err);
    }
  }

  function renderBgGrid() {
    const host = $('#bg-grid');
    if (!host) return;
    const tiles = BG.items.map((item) => {
      const active = item.id === BG.current ? ' active' : '';
      const del = item.origin === 'custom'
        ? `<button class="bg-tile-del" data-bgdel="${esc(item.id)}" title="删除这张">${icon('close')}</button>`
        : '';
      return `
        <div class="bg-tile${active}" data-bgid="${esc(item.id)}" style="background-image:url('${esc(item.url)}')" title="${esc(item.name)}">
          ${del}
          <span class="bg-tile-check">${icon('check')}</span>
          <span class="bg-tile-name">${esc(item.name)}</span>
        </div>`;
    }).join('');
    const none = `<div class="bg-tile none${BG.current === 'none' ? ' active' : ''}" data-bgid="none">
      ${icon('grid')}<span>无背景</span>
      <span class="bg-tile-check">${icon('check')}</span></div>`;
    host.innerHTML = none + tiles;

    host.querySelectorAll('[data-bgid]').forEach((tile) => {
      tile.addEventListener('click', async (event) => {
        if (event.target.closest('[data-bgdel]')) return;
        const id = tile.dataset.bgid;
        BG.current = id;
        const item = BG.items.find((x) => x.id === id);
        BG.palette = item ? item.palette : null;
        if (item) BG.currentUrl = item.url;
        renderBgGrid();
        applyBackgroundState();
        refreshAccent();
        renderPaletteHint();
        try {
          await api.post('/api/settings', { background_id: id });
          state.settings.background_id = id;
        } catch (err) { toast(err.message, 'err'); }
      });
    });

    host.querySelectorAll('[data-bgdel]').forEach((btn) => {
      btn.addEventListener('click', async (event) => {
        event.stopPropagation();
        const id = btn.dataset.bgdel;
        if (!confirm('删除这张背景图？')) return;
        try {
          await api.post('/api/background/remove', { id });
          toast('已删除', 'ok');
          await loadBackgrounds();
        } catch (err) { toast(err.message, 'err'); }
      });
    });
  }

  function renderPaletteHint() {
    const host = $('#palette-hint');
    if (!host) return;
    if (!BG.palette || BG.current === 'none') {
      host.innerHTML = `<span>当前没有背景图，配色使用默认 Google 蓝。</span>`;
      return;
    }
    const p = BG.palette;
    const dark = isDarkTheme();
    const primary = dark ? p.primary_dark : p.primary_light;
    host.innerHTML = `
      <span class="swatch" style="background:${esc(primary)}"></span>
      <span class="swatch" style="background:${esc(p.vivid || primary)}"></span>
      <span>从背景图取到色相 <b>${esc(String(p.hue))}°</b>，主色 <code>${esc(primary)}</code></span>
      <span class="muted">蒙层 ${dark ? '深色' : '浅色'} ${((dark ? p.scrim_dark : p.scrim_light) * 100).toFixed(0)}%</span>`;
  }

  async function uploadBackground(file) {
    // 先在浏览器里解码 + 取色（服务端没有图像库，这也是零依赖的一部分）
    const info = await analyzeImageFile(file);
    const res = await fetch('/api/background/upload', {
      method: 'POST',
      headers: {
        'X-Filename': encodeURIComponent(file.name),
        'X-Palette': encodeURIComponent(JSON.stringify(info.palette)),
        'X-Image-Size': info.size.join('x'),
      },
      body: file,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) throw new Error(data.error || '导入失败');
    // 保证前端拿到的配色和刚才算的一致
    if (data.item) data.item.palette = data.item.palette || info.palette;
    return data.item;
  }

  /* ---------------------------------------------------------------- 液态玻璃 */
  // 真实的折射由 ui/vendor/hyalite.js 提供（MIT，见 NOTICE.md）。
  // 它把「圆角矩形 SDF + 斯涅尔定律」算成一张位移图，做成 SVG 滤镜，
  // 再通过 backdrop-filter: url(#…) 弯折元素背后的画面。
  //
  // 参数解释（沿用该库的语义）：
  //   bevel      边缘斜面的宽度(px) —— 决定折射带有多宽
  //   thickness  玻璃"厚度"(px) —— 越厚，折射越强，但吸收也越强（整块会被压暗）
  //   blur       中心的基础模糊，小=清晰，这是和磨砂的分水岭
  //   dispersion 色散，边缘出现彩色镶边
  //   edge       内阴影高光强度，玻璃的体积感
  //   shade      光吸收系数
  //
  // 实测结论（很重要）：thickness 大时，折射与吸收会作用到整块玻璃而不只是边缘。
  // 该库的默认参数（thickness 59）是给"深色玻璃 + 亮背景"调的；照搬到浅色主题上，
  // 输入卡亮度会从 251 掉到 138，整块界面发灰——这就是"浅色主题但不浅"的原因。
  // 所以这里按主题分开给参数：浅色用薄玻璃（只在边缘折射，内部保持明亮），
  // 深色才用厚玻璃。
  function glassOptions(kind) {
    const dark = isDarkTheme();
    const profiles = {
      panel: dark
        ? { bevel: 46, thickness: 76, edgeW: 15, edge: 0.40, blur: 1.6, dispersion: 1.9, sat: 1.02, shade: 0.20 }
        : { bevel: 26, thickness: 16, edgeW: 13, edge: 0.34, blur: 1.4, dispersion: 1.5, sat: 1.04, shade: 0.02 },
      card: dark
        ? { bevel: 30, thickness: 52, edgeW: 10, edge: 0.34, blur: 1.2, dispersion: 1.6, sat: 1.02, shade: 0.16 }
        : { bevel: 20, thickness: 12, edgeW: 9, edge: 0.30, blur: 1.1, dispersion: 1.4, sat: 1.04, shade: 0.02 },
      chip: dark
        ? { bevel: 15, thickness: 30, edgeW: 6, edge: 0.62, blur: 0.5, dispersion: 1.4, shade: 0.10 }
        : { bevel: 12, thickness: 10, edgeW: 5, edge: 0.55, blur: 0.5, dispersion: 1.3, shade: 0.02 },
      tiny: dark
        ? { bevel: 12, thickness: 24, edgeW: 5, edge: 0.5, blur: 0.4, shade: 0.10 }
        : { bevel: 10, thickness: 8, edgeW: 4, edge: 0.45, blur: 0.4, dispersion: 1.2, shade: 0.02 },
    };
    return profiles[kind] || profiles.card;
  }

  // 只挂最外层的两块玻璃。它们是兄弟元素（同一 grid 的两个子项），互相不嵌套。
  //
  // 为什么内层卡片不能挂：.composer / .verdict-card 都在 .main 里面，而 .main 自己
  // 已经有 backdrop-filter。Chromium 里这会构成嵌套的 backdrop 根，子层过滤的是
  // 父层"已经过滤过的"结果，亮度连乘。实测：去掉内层填充后，输入卡区域亮度 76、
  // 工具条 4（近乎全黑），而周围是 231——整块输入框就成了界面上唯一的暗块。
  // 所以内层卡片只用半透明衬底，不再二次过滤；折射效果交给外层玻璃。
  const GLASS_TARGETS = [
    ['.sidebar', 'panel'],
    ['.main', 'panel'],
  ];

  function glassSupported() {
    return Boolean(window.Hyalite && window.Hyalite.supported && window.Hyalite.supported());
  }

  /** 给还没挂上的玻璃元素挂滤镜（新渲染出来的结果卡要再调一次）。 */
  function applyGlass() {
    if (!glassSupported()) {
      document.documentElement.dataset.glass = 'fallback';
      return;
    }
    document.documentElement.dataset.glass = 'on';
    for (const [selector, kind] of GLASS_TARGETS) {
      document.querySelectorAll(selector).forEach((el) => {
        if (el.dataset.glassOn === '1') return;
        try {
          window.Hyalite.attach(el, glassOptions(kind));
          el.dataset.glassOn = '1';
        } catch (err) {
          console.warn('液态玻璃挂载失败', selector, err);
        }
      });
    }
  }

  /**
   * 圆角/尺寸/主题变了之后重建。
   * 主题必须 detach + attach：浅色和深色用的玻璃厚度不同，`refresh` 只重建几何，
   * 不会换参数。
   */
  function refreshGlass() {
    if (!glassSupported()) return;
    for (const [selector, kind] of GLASS_TARGETS) {
      document.querySelectorAll(selector).forEach((el) => {
        if (el.dataset.glassOn !== '1') return;
        try {
          window.Hyalite.detach(el);
          window.Hyalite.attach(el, glassOptions(kind));
        } catch {
          // 重建失败就保持现状，界面上仍然是上一次的滤镜
        }
      });
    }
  }

  /* ---------------------------------------------------------------- 性能分级 */
  // 真液态玻璃（SVG 折射）是"每帧重算位移图"，核显机器扛不住。
  // 所以按实测帧率自动选档，用户也可以在设置里手动锁死。
  //
  //   quality  精致：SVG 折射
  //   balanced 均衡：普通 backdrop-filter 模糊
  //   smooth   流畅：完全不用实时模糊，面板改成不透明衬底

  const PERF = { fps: 0, resolved: 'lens', measured: false, baking: false };

  // 烘焙的玻璃目标：只有两块大面积面板值得做。
  // 卡片太小，烘焙反而浪费，直接用半透明衬底即可。
  const LENS_TARGETS = [
    ['.sidebar', { band: 42, strength: 2.8, specular: 0.42 }, '--lens-bg'],
    ['.main', { band: 42, strength: 2.8, specular: 0.38 }, '--lens-bg'],
  ];

  /** 把折射烘焙成静态图（零运行期成本）。背景没选图时返回 false。 */
  async function bakeGlass() {
    if (!window.WetLens || PERF.baking) return false;
    const url = BG.currentUrl || '';
    if (!url) return false;
    PERF.baking = true;
    try {
      const ok = await window.WetLens.bakeAll(LENS_TARGETS, url);
      if (!ok) window.__lensError = '背景图未加载或烘焙未产出';
      return ok;
    } catch (err) {
      console.warn('玻璃烘焙失败', err);
      window.__lensError = String(err && err.message || err);
      return false;
    } finally {
      PERF.baking = false;
    }
  }

  /** 窗口尺寸/背景/主题变了都要重新烘焙。 */
  let bakeTimer = 0;
  function scheduleBake() {
    clearTimeout(bakeTimer);
    bakeTimer = setTimeout(() => {
      if (PERF.resolved === 'lens') bakeGlass();
    }, 220);
  }

  /** 用 requestAnimationFrame 实测约 1.2 秒的帧率。
   *
   * 加超时兜底：窗口被隐藏、最小化、或系统节流时 rAF 可能根本不回调，
   * 那种情况下 Promise 会永远挂着，"正在测帧率…"就一直不消失。
   * 超时就按已统计到的帧数结算，一帧都没有则记 0（后面会走保守档）。
   */
  function measureFps(duration = 1200) {
    return new Promise((resolve) => {
      let frames = 0;
      let done = false;
      const start = performance.now();

      const finish = () => {
        if (done) return;
        done = true;
        const elapsed = Math.max(1, performance.now() - start);
        resolve(frames > 0 ? Math.round(frames / (elapsed / 1000)) : 0);
      };

      const tick = (now) => {
        if (done) return;
        frames += 1;
        if (now - start < duration) requestAnimationFrame(tick);
        else finish();
      };

      requestAnimationFrame(tick);
      setTimeout(finish, duration + 1500);  // 兜底
    });
  }

  function resolvePerfMode() {
    const mode = state.settings.perf_mode || 'auto';
    if (mode !== 'auto') return mode;
    // 烘焙方案（lens）是零运行期成本的，任何机器都能开，
    // 所以自动档直接选它；只有烘焙失败才回落到普通模糊。
    return 'lens';
  }

  /** 把已经挂上的折射滤镜全部摘掉（切到低性能档时要还原）。 */
  function detachGlass() {
    if (!glassSupported()) return;
    for (const [selector] of GLASS_TARGETS) {
      document.querySelectorAll(selector).forEach((el) => {
        if (el.dataset.glassOn !== '1') return;
        try {
          window.Hyalite.detach(el);
        } catch {}
        el.dataset.glassOn = '';
      });
    }
    document.documentElement.dataset.glass = 'off';
  }

  function applyPerfMode() {
    const resolved = resolvePerfMode();
    PERF.resolved = resolved;
    document.documentElement.dataset.perf = resolved;

    if (resolved === 'lens') {
      detachGlass();                       // 先摘掉实时滤镜
      bakeGlass().then((ok) => {
        if (!ok) {
          // 没有背景图或烘焙失败：退回普通模糊，界面不会变丑
          document.documentElement.dataset.perf = 'balanced';
          PERF.resolved = 'balanced';
          updatePerfReadout();
        }
      });
    } else if (resolved === 'quality') {
      applyGlass();
    } else {
      detachGlass();
    }
    updatePerfReadout();
  }

  function updatePerfReadout() {
    const host = $('#perf-readout');
    if (!host) return;
    const label = {
      lens: '液态玻璃（烘焙，零开销）',
      quality: '实时折射（会卡）',
      balanced: '普通模糊',
      smooth: '无实时模糊',
    };
    const auto = (state.settings.perf_mode || 'auto') === 'auto';
    const fps = PERF.measured ? `实测 ${PERF.fps} FPS · ` : '';
    host.textContent = `${fps}当前${label[PERF.resolved] || PERF.resolved}${auto ? ' · 自动' : ' · 手动'}`;
  }

  async function initPerf() {
    applyPerfMode();               // 先用保守档渲染，避免一进来就卡
    try {
      PERF.fps = await measureFps();
      PERF.measured = true;
    } catch {
      PERF.fps = 0;
      PERF.measured = true;
    }
    applyPerfMode();
  }

  /* ---------------------------------------------------------------- 主题 */
  function applyTheme(theme, persist = true) {
    const next = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.dataset.theme = next;
    $('#theme-icon').innerHTML = `<use href="#i-${next === 'light' ? 'sun' : 'moon'}"/>`;
    // 「跟随系统」模式不落盘，否则下次启动会记住当时的具体值而不是继续跟随
    if (persist) {
      try { localStorage.setItem('wet-theme', next); } catch {}
    }
    // 明暗切换会换用另一套主色（浅色用深主色、深色用亮主色），必须重算
    refreshAccent();
    applyScrim(BG.palette);
    renderPaletteHint();
    scheduleBake();
    requestAnimationFrame(() => {
      if (PERF.resolved === 'quality') refreshGlass();
    });
  }

  function systemTheme() {
    try {
      return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    } catch { return 'light'; }
  }

  function initTheme() {
    // index.html 里的内联脚本已经根据系统偏好先定好了主题，这里只补图标
    const current = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
    applyTheme(current);

    $('#btn-theme').addEventListener('click', () => {
      const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
      applyTheme(next);
      api.post('/api/settings', { theme: next }).catch(() => {});
      if ($('#set-theme')) $('#set-theme').value = next;
      state.settings.theme = next;
    });

    // 用户选「跟随系统」时实时响应系统切换
    try {
      window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (event) => {
        if (state.settings.theme === 'auto') applyTheme(event.matches ? 'dark' : 'light', false);
      });
    } catch {}
  }

  /* ---------------------------------------------------------------- 导航 */
  const VIEW_TITLE = { home: '翻译', kb: '知识库', tools: '工具', history: '历史', settings: '设置', about: '关于' };

  function go(view) {
    state.view = view;
    $$('.view').forEach((node) => node.classList.toggle('active', node.id === `view-${view}`));
    $$('.nav-item').forEach((node) => node.classList.toggle('active', node.dataset.view === view));
    $('#crumb').textContent = VIEW_TITLE[view] || '';
    $('#viewport').scrollTop = 0;
    if (view === 'tools') loadTools();
    if (view === 'history') loadHistory();
    if (view === 'kb' && !state.entries.length) loadKb();
    if (view === 'settings') fillSettings();
  }

  /* ---------------------------------------------------------------- 骨架屏 */
  function skeleton() {
    return `
      <div class="result-stack">
        <div class="card skeleton-card">
          <div class="sk-line tall"></div>
          <div class="sk-line w85"></div>
          <div class="sk-line w60"></div>
          <div class="sk-line w40"></div>
        </div>
        <div class="two-col">
          <div class="card skeleton-card">
            <div class="sk-line w40"></div><div class="sk-line w85"></div><div class="sk-line w60"></div>
          </div>
          <div class="card skeleton-card">
            <div class="sk-line w40"></div><div class="sk-line w60"></div><div class="sk-line w85"></div>
          </div>
        </div>
      </div>`;
  }

  /* ---------------------------------------------------------------- 简易 Markdown */
  function mdToHtml(md) {
    const lines = String(md || '').replace(/\r\n/g, '\n').split('\n');
    const out = [];
    let listType = null;

    const inline = (text) =>
      esc(text)
        .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
        .replace(/`([^`]+)`/g, '<code>$1</code>');

    const closeList = () => {
      if (listType) { out.push(`</${listType}>`); listType = null; }
    };

    for (const raw of lines) {
      const line = raw.trimEnd();
      if (!line.trim()) { closeList(); continue; }
      const heading = line.match(/^#{1,6}\s+(.*)$/);
      if (heading) {
        closeList();
        out.push(`<h3>${inline(heading[1])}</h3>`);
        continue;
      }
      const ordered = line.match(/^\s*(\d+)[.、)]\s+(.*)$/);
      if (ordered) {
        if (listType !== 'ol') { closeList(); out.push('<ol>'); listType = 'ol'; }
        out.push(`<li>${inline(ordered[2])}</li>`);
        continue;
      }
      const bullet = line.match(/^\s*[-*·]\s+(.*)$/);
      if (bullet) {
        if (listType !== 'ul') { closeList(); out.push('<ul>'); listType = 'ul'; }
        out.push(`<li>${inline(bullet[1])}</li>`);
        continue;
      }
      closeList();
      out.push(`<p>${inline(line)}</p>`);
    }
    closeList();
    return out.join('');
  }

  /* ---------------------------------------------------------------- 结果渲染 */
  function renderResult(result) {
    state.lastResult = result;
    const host = $('#result');
    if (!host) return;

    const verdict = result.verdict || {};
    const sev = (verdict.severity || 'medium').toLowerCase();
    const conf = Math.round((Number(verdict.confidence) || 0) * 100);
    const KIND_NOTE = {
      symptom: '按症状推测',
      driver: '凭驱动名判断',
      playbook: '走的是排查手册',
      generic: '未精确命中',
    };    const kindNote = KIND_NOTE[result.kind] ? `<span class="meta-chip">${KIND_NOTE[result.kind]}</span>` : '';

    const codes = (result.codes || []).slice(0, 6);
    const copyPool = [];

    /* --- 结论卡 --- */
    const codeChips = codes.length
      ? `<span class="meta-chip">命中的码 ${codes.map((c) => `<b>${esc(c)}</b>`).join('、')}</span>`
      : '';
    const catChip = verdict.category
      ? `<span class="meta-chip">${icon('doc')}${esc(CAT_LABEL[verdict.category] || verdict.category)}</span>`
      : '';

    let html = `
      <div class="result-stack">
        <article class="verdict-card sev-${esc(sev)}">
          <div class="verdict-top">
            <div class="sev-badge">${icon('alert')}${esc(verdict.severity_label || SEV_LABEL[sev] || '')}</div>
            <div class="conf">
              <span class="conf-num">${conf}%</span>
              <span class="conf-label">置信度</span>
            </div>
          </div>
          <h2 class="verdict-title">${esc(verdict.title || '')}</h2>
          <p class="verdict-plain">${esc(verdict.plain || '')}</p>
          <div class="verdict-meta">${catChip}${codeChips}${kindNote}</div>
          ${verdict.meaning ? `<div class="verdict-meaning">${esc(verdict.meaning)}</div>` : ''}
          <div class="verdict-actions">
            <button class="ghost tiny" data-act="copy-report">${icon('copy')}复制报告</button>
            <button class="ghost tiny" data-act="export">${icon('download')}导出 .md</button>
          </div>
        </article>`;

    /* --- 两列：原因 + 依据 --- */
    const causes = (result.causes || []).filter(Boolean);
    const diagnostics = result.diagnostics || [];
    const signals = result.signals || [];

    const causeHtml = causes.length
      ? `<ul class="cause-list">${causes.map((c) => `<li>${esc(c)}</li>`).join('')}</ul>`
      : `<p class="evidence-empty">这条记录没有收录具体原因，看下面的修复顺序。</p>`;

    const evidenceRows = [];
    for (const note of diagnostics.slice(0, 4)) {
      const cls = note.level === 'warn' ? 'warn-row' : note.level === 'muted' ? 'muted-row' : '';
      evidenceRows.push(`<div class="evidence-row ${cls}"><span class="dot"></span><span><b>${esc(note.title)}</b> ${esc(note.text)}</span></div>`);
    }
    if (!evidenceRows.length && signals.length) {
      const shown = signals.slice(0, 5).map((s) => `<b>${esc(s.raw)}</b>`).join('、');
      evidenceRows.push(`<div class="evidence-row"><span class="dot"></span><span>从输入里抽到了 ${signals.length} 个信号：${shown}</span></div>`);
    }
    if (!evidenceRows.length) {
      evidenceRows.push(`<div class="evidence-row muted-row"><span class="dot"></span><span>没有可展示的识别依据。</span></div>`);
    }

    html += `
        <div class="two-col">
          <section class="card block">
            <h3 class="block-title">${icon('alert')}可能的原因</h3>
            ${causeHtml}
          </section>
          <section class="card block">
            <h3 class="block-title">${icon('search')}识别依据</h3>
            <div class="evidence">${evidenceRows.join('')}</div>
          </section>
        </div>`;

    /* --- 修复步骤 --- */
    const fixes = (result.fixes || []).filter((f) => f && (f.title || f.detail || f.cmd));
    if (fixes.length) {
      const steps = fixes
        .map((fix, i) => {
          let cmdHtml = '';
          if (fix.cmd) {
            const idx = copyPool.push(fix.cmd) - 1;
            cmdHtml = `<div class="cmd"><code>${esc(fix.cmd)}</code><button class="copy-btn" data-copy="${idx}" title="复制命令">${icon('copy')}</button></div>`;
          }
          return `<li class="step">
            <div class="step-num">${i + 1}</div>
            <div class="step-body">
              <h4>${esc(fix.title || '')}</h4>
              ${fix.detail ? `<p>${esc(fix.detail)}</p>` : ''}
              ${cmdHtml}
            </div>
          </li>`;
        })
        .join('');
      html += `
        <section class="card block">
          <h3 class="block-title">${icon('check')}怎么修 <span class="muted">按省事程度排序</span></h3>
          <ol class="step-list">${steps}</ol>
        </section>`;
    }

    /* --- AI 复述 --- */
    const ai = result.ai || {};
    if (ai.used && ai.text) {
      html += `
        <section class="ai-block">
          <div class="ai-head">
            <span class="ai-badge">${icon('sparkles')}AI 复述</span>
            <span class="ai-model">${esc(ai.model || '')}</span>
          </div>
          <div class="prose">${mdToHtml(ai.text)}</div>
        </section>`;
    } else if (ai.error) {
      html += `
        <section class="card block">
          <div class="evidence-row warn-row"><span class="dot"></span>
            <span><b>AI 复述没成功</b> ${esc(ai.error)}。上面的离线结论不受影响，照它做就行。</span>
          </div>
        </section>`;
    }

    /* --- 延伸排查 --- */
    const extra = result.extra_playbook;
    if (extra && (extra.fixes || []).length) {
      const rows = extra.fixes
        .map((f) => {
          let cmd = '';
          if (f.cmd) {
            const idx = copyPool.push(f.cmd) - 1;
            cmd = `<div class="cmd"><code>${esc(f.cmd)}</code><button class="copy-btn" data-copy="${idx}" title="复制命令">${icon('copy')}</button></div>`;
          }
          return `<li class="step"><div class="step-body"><h4>${esc(f.title || '')}</h4>${f.detail ? `<p>${esc(f.detail)}</p>` : ''}${cmd}</div></li>`;
        })
        .join('');
      html += `
        <section class="card block collapse">
          <button class="collapse-head" data-act="toggle-collapse">
            ${icon('book')}延伸排查 · ${esc(extra.title || '')}
            ${icon('chevron', 'ic chev')}
          </button>
          <div class="collapse-body">
            <p class="evidence-empty" style="margin-bottom:10px">${esc(extra.plain || '')}</p>
            <ol class="step-list">${rows}</ol>
          </div>
        </section>`;
    }

    /* --- 相关条目 --- */
    const related = result.related || [];
    if (related.length) {
      html += `
        <div class="related-row">
          <span class="related-label">顺带一提</span>
          ${related
            .slice(0, 4)
            .map(
              (r) =>
                `<button class="chip" data-entry="${esc(r.id)}" title="${esc(r.plain)}">${esc(r.title)}</button>`
            )
            .join('')}
        </div>`;
    }

    /* --- 原始输入 --- */
    const query = String(result.query || '').slice(0, 4000);
    if (query) {
      html += `
        <details class="card raw">
          <summary>${icon('doc')}原始输入</summary>
          <div class="raw-body">${esc(query)}</div>
        </details>`;
    }

    html += `</div>`;
    host.innerHTML = html;

    // 结果卡是新插入的：只有精致档才挂折射滤镜，其它档什么都不做
    if (PERF.resolved === 'quality') applyGlass();

    /* 绑定交互 */
    host.querySelectorAll('[data-copy]').forEach((btn) => {
      btn.addEventListener('click', () => copyText(copyPool[Number(btn.dataset.copy)] || '', '命令已复制'));
    });
    host.querySelectorAll('[data-entry]').forEach((btn) => {
      btn.addEventListener('click', () => analyzeEntry(btn.dataset.entry));
    });
    const copyReport = host.querySelector('[data-act="copy-report"]');
    if (copyReport) copyReport.addEventListener('click', () => copyText(result.report_markdown || '', '报告已复制，可直接发群里'));
    const exportBtn = host.querySelector('[data-act="export"]');
    if (exportBtn) exportBtn.addEventListener('click', () => exportMarkdown(result));
    const collapse = host.querySelector('[data-act="toggle-collapse"]');
    if (collapse) collapse.addEventListener('click', () => collapse.closest('.collapse').classList.toggle('open'));
  }

  function exportMarkdown(result) {
    const verdict = result.verdict || {};
    const title = String(verdict.title || 'Windows 错误分析').replace(/[\\/:*?"<>|]/g, '_');
    const body = result.report_markdown || '';
    const blob = new Blob([body], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${title}.md`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
    toast('已导出 Markdown 报告', 'ok');
  }

  /* ---------------------------------------------------------------- 分析 */
  function setBusy(busy) {
    state.busy = busy;
    const btn = $('#btn-analyze');
    if (!btn) return;
    btn.disabled = busy;
    btn.innerHTML = busy
      ? `${icon('translate')}<span>翻译中…</span>`
      : `${icon('translate')}<span>开始翻译</span><kbd>Ctrl ↵</kbd>`;
  }

  async function analyze(text, { fromFile = null } = {}) {
    if (state.busy) return;
    const content = String(text || '').trim();
    if (!content && !fromFile) {
      toast('先粘一段报错内容进来', 'err');
      $('#input')?.focus();
      return;
    }
    go('home');
    setBusy(true);
    $('#result').innerHTML = skeleton();
    try {
      const data = fromFile ? await api.upload(fromFile) : await api.post('/api/analyze', { text: content, use_ai: true });
      renderResult(data);
      if (data.history_id) refreshCounts();
      const sev = data.verdict?.severity;
      if (sev === 'critical') toast('这是个致命错误，建议马上处理', 'err', 3200);
    } catch (err) {
      $('#result').innerHTML = `
        <div class="card block">
          <div class="evidence-row warn-row"><span class="dot"></span>
            <span><b>分析失败</b> ${esc(err.message || err)}</span>
          </div>
        </div>`;
      toast(err.message || '分析失败', 'err', 3200);
    } finally {
      setBusy(false);
    }
  }

  async function analyzeEntry(entryId) {
    if (state.busy) return;
    go('home');
    setBusy(true);
    $('#result').innerHTML = skeleton();
    try {
      const data = await api.post('/api/analyze-entry', { id: entryId });
      renderResult(data);
    } catch (err) {
      toast(err.message || '打开条目失败', 'err');
    } finally {
      setBusy(false);
    }
  }

  /* ---------------------------------------------------------------- 输入区 */
  function bindComposer() {
    const input = $('#input');
    const count = () => {
      const len = input.value.length;
      $('#char-count').textContent = len > 1000 ? `${(len / 1000).toFixed(1)}k 字` : `${len} 字`;
      input.style.height = 'auto';
      input.style.height = Math.min(input.scrollHeight, window.innerHeight * 0.46) + 'px';
    };
    input.addEventListener('input', count);

    $('#btn-analyze').addEventListener('click', () => analyze(input.value));

    $('#btn-clear').addEventListener('click', () => {
      input.value = '';
      count();
      $('#result').innerHTML = '';
      state.lastResult = null;
      input.focus();
    });

    $('#btn-paste').addEventListener('click', async () => {
      try {
        const text = await navigator.clipboard.readText();
        if (!text.trim()) { toast('剪贴板是空的', 'err'); return; }
        input.value = text;
        count();
        toast('已从剪贴板粘贴', 'ok', 1600);
      } catch {
        toast('浏览器不给读剪贴板，直接 Ctrl+V 粘贴吧', 'err', 2600);
        input.focus();
      }
    });

    const fileInput = $('#file-input');
    $('#btn-file').addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', () => {
      const file = fileInput.files?.[0];
      if (file) {
        input.value = `[文件] ${file.name} · ${(file.size / 1024).toFixed(1)} KB`;
        count();
        analyze(file.name, { fromFile: file });
      }
      fileInput.value = '';
    });

    document.addEventListener('keydown', (event) => {
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
        event.preventDefault();
        analyze(input.value);
      }
      if (event.key === 'Escape' && document.activeElement === input) input.blur();
    });

    /* 拖拽 */
    const composer = $('#composer');
    let dragDepth = 0;
    const stop = (event) => { event.preventDefault(); event.stopPropagation(); };

    window.addEventListener('dragover', stop);
    window.addEventListener('drop', (event) => {
      stop(event);
      dragDepth = 0;
      composer.classList.remove('dragging');
    });
    composer.addEventListener('dragenter', (event) => {
      stop(event);
      dragDepth += 1;
      composer.classList.add('dragging');
    });
    composer.addEventListener('dragover', stop);
    composer.addEventListener('dragleave', (event) => {
      stop(event);
      dragDepth = Math.max(0, dragDepth - 1);
      if (!dragDepth) composer.classList.remove('dragging');
    });
    composer.addEventListener('drop', (event) => {
      stop(event);
      dragDepth = 0;
      composer.classList.remove('dragging');
      const file = event.dataTransfer?.files?.[0];
      if (!file) return;
      input.value = `[文件] ${file.name} · ${(file.size / 1024).toFixed(1)} KB`;
      count();
      analyze(file.name, { fromFile: file });
    });

    input.addEventListener('paste', () => setTimeout(count, 0));
    count();
  }

  /* ---------------------------------------------------------------- 示例 */
  function renderSamples() {
    const host = $('#samples');
    if (!host) return;
    host.innerHTML = `<span class="related-label">试试</span>${state.samples
      .map((s) => `<button class="chip" data-sample="${esc(s.text)}">${esc(s.label)}</button>`)
      .join('')}`;
    host.querySelectorAll('[data-sample]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const input = $('#input');
        input.value = btn.dataset.sample;
        input.dispatchEvent(new Event('input'));
        input.focus();
      });
    });
  }

  /* ---------------------------------------------------------------- 本机快照 */
  function renderSystem(system) {
    state.system = system;
    const grid = $('#sys-grid');
    const summary = $('#sys-summary');
    if (!grid) return;
    if (!system || !system.available) {
      grid.innerHTML = `<div class="sys-empty">${esc(system?.error || '暂时读不到本机信息。')}</div>`;
      if (summary) summary.textContent = '';
      return;
    }
    if (summary) summary.textContent = system.summary || '';

    const items = [];
    const push = (k, v) => { if (v !== undefined && v !== null && String(v).trim() !== '') items.push([k, v]); };
    push('系统', `${system.os_caption || ''} ${system.os_build ? 'Build ' + system.os_build : ''}`.trim());
    push('机型', system.model);
    push('CPU', [system.cpu, system.cpu_cores].filter(Boolean).join(' · '));
    push('内存', system.ram_total_gb ? `${system.ram_total_gb} GB（可用 ${system.ram_free_gb ?? '?'} GB）` : '');
    push('显卡', system.gpu);
    push('显卡驱动', system.gpu_driver);
    push('系统盘', system.system_drive_free_gb != null ? `剩余 ${system.system_drive_free_gb} / ${system.system_drive_total_gb} GB` : '');
    push('磁盘', (system.disks || []).map((d) => `${d.model || '?'} ${d.size_gb || '?'}GB`).join('；'));
    push('已运行', system.uptime);
    push('崩溃转储', system.minidumps != null ? `${system.minidumps} 个${system.latest_dump_time ? ' · 最近 ' + system.latest_dump_time : ''}` : '');
    push('待重启更新', system.pending_reboot ? '有未完成的更新，需要重启' : '无');

    grid.innerHTML = items
      .map(([k, v]) => `<div class="sys-item"><div class="sys-k">${esc(k)}</div><div class="sys-v" title="${esc(v)}">${esc(v)}</div></div>`)
      .join('');

    const errors = system.recent_errors || [];
    if (errors.length) {
      const rows = errors
        .slice(0, 4)
        .map((e) => {
          const msg = String(e.message || '').slice(0, 90);
          return `<button class="kb-card" data-syserr="${esc(`${e.provider} 事件 ${e.id}：${e.message || ''}`)}">
            <div class="kb-top"><span class="sev-dot ${e.id === 41 || e.id === 1001 ? 'critical' : 'high'}"></span>
              <span class="kb-title" style="font-size:12px">${esc(e.provider || '')} · 事件 ${esc(e.id)}</span>
              <span class="kb-cat">${esc(String(e.time || '').slice(5, 16))}</span>
            </div>
            <div class="kb-plain">${esc(msg)}</div>
          </button>`;
        })
        .join('');
      grid.insertAdjacentHTML(
        'afterend',
        `<div class="kb-grid" id="sys-errors" style="margin-top:10px">${rows}</div>`
      );
      $$('#sys-errors [data-syserr]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const input = $('#input');
          input.value = btn.dataset.syserr;
          input.dispatchEvent(new Event('input'));
          analyze(btn.dataset.syserr);
        });
      });
    }
  }

  async function loadSystem(force = false) {
    try {
      const data = await api.get(`/api/system${force ? '?refresh=1' : ''}`);
      renderSystem(data.system);
    } catch (err) {
      renderSystem({ available: false, error: err.message });
    }
  }

  /* ---------------------------------------------------------------- 知识库 */
  async function loadKb() {
    try {
      const data = await api.get('/api/entries?limit=500');
      state.entries = data.items || [];
      renderKb();
    } catch (err) {
      $('#kb-list').innerHTML = `<div class="empty">${icon('alert')}<div>知识库读取失败：${esc(err.message)}</div></div>`;
    }
  }

  function renderKb(query = '') {
    const host = $('#kb-list');
    if (!host) return;
    const q = query.trim().toLowerCase();
    const items = state.entries.filter((item) => {
      if (!q) return true;
      return [item.title, item.plain, (item.codes || []).join(' '), (item.tags || []).join(' ')]
        .join(' ')
        .toLowerCase()
        .includes(q);
    });
    if (!items.length) {
      host.innerHTML = `<div class="empty">${icon('search')}<div>没有匹配的条目</div></div>`;
      return;
    }
    items.sort((a, b) => (SEV_ORDER[a.severity] ?? 9) - (SEV_ORDER[b.severity] ?? 9));
    host.innerHTML = items
      .slice(0, 240)
      .map(
        (item) => `
        <button class="kb-card" data-entry="${esc(item.id)}">
          <div class="kb-top">
            <span class="sev-dot ${esc(item.severity)}"></span>
            <span class="kb-title">${esc(item.title)}</span>
            <span class="kb-cat">${esc(CAT_LABEL[item.category] || item.category)}</span>
          </div>
          <div class="kb-plain">${esc(item.plain)}</div>
          <div class="kb-codes">${(item.codes || [])
            .slice(0, 3)
            .map((c) => `<span class="kb-code">${esc(c)}</span>`)
            .join('')}</div>
        </button>`
      )
      .join('');
    host.querySelectorAll('[data-entry]').forEach((btn) => {
      btn.addEventListener('click', () => analyzeEntry(btn.dataset.entry));
    });
  }

  /* ---------------------------------------------------------------- 历史 */
  async function loadHistory() {
    const host = $('#his-list');
    if (!host) return;
    const q = $('#his-search')?.value || '';
    try {
      const data = await api.get(`/api/history?limit=80&q=${encodeURIComponent(q)}`);
      const items = data.items || [];
      if (!items.length) {
        host.innerHTML = `<div class="empty">${icon('clock')}<div>${q ? '没有匹配的记录' : '还没有分析记录'}</div></div>`;
        return;
      }
      host.innerHTML = items
        .map(
          (item) => `
        <div class="his-item" data-id="${item.id}">
          <span class="sev-dot ${esc(item.severity)}"></span>
          <div class="his-main">
            <div class="his-title">${esc(item.title || '未识别')}</div>
            <div class="his-plain">${esc(item.plain || item.query || '')}</div>
          </div>
          <div class="his-side">
            <span class="his-time">${esc(item.created_at)}</span>
            <button class="his-del" data-del="${item.id}" title="删除">${icon('trash')}</button>
          </div>
        </div>`
        )
        .join('');
      host.querySelectorAll('.his-item').forEach((row) => {
        row.addEventListener('click', async (event) => {
          if (event.target.closest('[data-del]')) return;
          const data = await api.get(`/api/history/${row.dataset.id}`).catch(() => null);
          if (data?.item?.payload?.verdict) {
            go('home');
            renderResult(data.item.payload);
          } else {
            toast('这条记录的详情读不出来', 'err');
          }
        });
      });
      host.querySelectorAll('[data-del]').forEach((btn) => {
        btn.addEventListener('click', async (event) => {
          event.stopPropagation();
          await api.del(`/api/history/${btn.dataset.del}`).catch(() => {});
          refreshCounts();
          loadHistory();
        });
      });
    } catch (err) {
      host.innerHTML = `<div class="empty">${icon('alert')}<div>${esc(err.message)}</div></div>`;
    }
  }

  async function refreshCounts() {
    try {
      const data = await api.get('/api/bootstrap');
      state.kbStats = data.kb || {};
      applyBootstrapMeta(data);
    } catch {}
  }

  function applyBootstrapMeta(data) {
    const kbTotal = data.kb?.total ?? 0;
    const hisTotal = data.store?.history_total ?? 0;
    if ($('#kb-count')) $('#kb-count').textContent = kbTotal;
    if ($('#his-count')) $('#his-count').textContent = hisTotal;
    if ($('#hero-kb')) $('#hero-kb').textContent = kbTotal;
    if ($('#about-kb')) $('#about-kb').textContent = kbTotal;
    if ($('#brand-version')) $('#brand-version').textContent = 'v' + (data.app?.version || '1.0.0');
    if ($('#about-version')) $('#about-version').textContent = 'v' + (data.app?.version || '1.0.0');
    if ($('#data-kv') && data.store) {
      $('#data-kv').innerHTML = `
        <div class="kv-row"><span class="k">历史记录</span><span class="v">${hisTotal} 条</span></div>
        <div class="kv-row"><span class="k">知识条目</span><span class="v">${kbTotal} 条 · 索引 ${data.kb?.codes_indexed ?? 0} 个代码</span></div>
        <div class="kv-row"><span class="k">数据库</span><span class="v">${esc(data.store.db_path || '')}</span></div>
        <div class="kv-row"><span class="k">占用体积</span><span class="v">${((data.store.db_size || 0) / 1024).toFixed(1)} KB</span></div>`;
      if ($('#db-path-text')) $('#db-path-text').textContent = data.store.db_path || '';
    }
  }

  /* ---------------------------------------------------------------- 设置 */
  const PRESETS = {
    deepseek: { base: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
    openai: { base: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
    ollama: { base: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:7b' },
    lmstudio: { base: 'http://127.0.0.1:1234/v1', model: 'local-model' },
  };

  function fillSettings() {
    const s = state.settings || {};
    $('#set-ai-enabled').checked = !!s.ai_enabled;
    $('#set-ai-enabled-label').textContent = s.ai_enabled ? '已启用' : '已关闭';
    $('#set-base-url').value = s.ai_base_url || '';
    $('#set-model').value = s.ai_model || '';
    $('#set-key').value = s.ai_api_key_set ? s.ai_api_key : '';
    $('#set-key').placeholder = s.ai_api_key_set ? '已保存（留空则不改动）' : 'sk-…（只存在本机 sqlite）';
    $('#set-temp').value = s.ai_temperature ?? 0.3;
    $('#temp-val').textContent = String(s.ai_temperature ?? 0.3);
    $('#set-timeout').value = s.ai_timeout ?? 45;
    $('#set-theme').value = (s.theme === 'auto' || !s.theme) ? 'auto' : document.documentElement.dataset.theme;
    $('#set-limit').value = s.history_limit ?? 200;
    $('#set-sysinfo').checked = s.auto_system_info !== false;
    if ($('#set-bg-opacity')) {
      const opacity = Number(s.bg_opacity ?? 100);
      $('#set-bg-opacity').value = opacity;
      $('#bg-opacity-val').textContent = `${opacity}%`;
    }
    if ($('#set-bg-blur')) {
      const blur = Number(s.bg_blur ?? 0);
      $('#set-bg-blur').value = blur;
      $('#bg-blur-val').textContent = `${blur}px`;
    }
    if ($('#set-accent-follow')) {
      $('#set-accent-follow').checked = s.accent_follow !== false;
    }
    if ($('#set-perf')) {
      $('#set-perf').value = s.perf_mode || 'auto';
    }
  }

  function bindSettings() {
    // ---- 背景与配色
    const opacityInput = $('#set-bg-opacity');
    const blurInput = $('#set-bg-blur');
    if (opacityInput) {
      opacityInput.addEventListener('input', () => {
        const value = Number(opacityInput.value);
        state.settings.bg_opacity = value;
        $('#bg-opacity-val').textContent = `${value}%`;
        applyBackgroundState();
      });
      opacityInput.addEventListener('change', () => {
        api.post('/api/settings', { bg_opacity: Number(opacityInput.value) }).catch(() => {});
      });
    }
    if (blurInput) {
      blurInput.addEventListener('input', () => {
        const value = Number(blurInput.value);
        state.settings.bg_blur = value;
        $('#bg-blur-val').textContent = `${value}px`;
        applyBackgroundState();
      });
      blurInput.addEventListener('change', () => {
        api.post('/api/settings', { bg_blur: Number(blurInput.value) }).catch(() => {});
      });
    }
    const followInput = $('#set-accent-follow');
    if (followInput) {
      followInput.addEventListener('change', async () => {
        const on = followInput.checked;
        state.settings.accent_follow = on;
        refreshAccent();
        renderPaletteHint();
        try {
          await api.post('/api/settings', { accent_follow: on });
          toast(on ? '配色已跟随背景' : '已切回默认 Google 蓝', 'ok', 1800);
        } catch (err) { toast(err.message, 'err'); }
      });
    }
    const bgUpload = $('#btn-bg-upload');
    const bgFile = $('#bg-file-input');
    if (bgUpload && bgFile) {
      bgUpload.addEventListener('click', () => bgFile.click());
      bgFile.addEventListener('change', async () => {
        const file = bgFile.files?.[0];
        bgFile.value = '';
        if (!file) return;
        try {
          toast('正在导入并分析配色…', 'info', 2200);
          const item = await uploadBackground(file);
          await loadBackgrounds();
          BG.current = item.id;
          BG.currentUrl = item.url;
          BG.palette = item.palette;
          renderBgGrid();
          applyBackgroundState();
          refreshAccent();
          renderPaletteHint();
          toast('已导入，配色已按这张图重算', 'ok');
        } catch (err) { toast(err.message, 'err', 3200); }
      });
    }
    const bgRefresh = $('#btn-bg-refresh');
    if (bgRefresh) bgRefresh.addEventListener('click', () => loadBackgrounds());

    $('#set-ai-enabled').addEventListener('change', (event) => {
      $('#set-ai-enabled-label').textContent = event.target.checked ? '已启用' : '已关闭';
    });
    $('#set-temp').addEventListener('input', (event) => {
      $('#temp-val').textContent = event.target.value;
    });
    $('#set-theme').addEventListener('change', (event) => {
      const value = event.target.value;
      state.settings.theme = value;
      applyTheme(value === 'auto' ? systemTheme() : value, value !== 'auto');
      api.post('/api/settings', { theme: value }).catch(() => {});
    });

    // ---- 性能模式
    if ($('#set-perf')) {
      $('#set-perf').addEventListener('change', async (event) => {
        const value = event.target.value;
        state.settings.perf_mode = value;
        applyPerfMode();
        try {
          await api.post('/api/settings', { perf_mode: value });
          toast(
            value === 'smooth' ? '已切到流畅模式：关掉实时模糊'
              : value === 'balanced' ? '已切到均衡模式：普通模糊'
              : value === 'quality' ? '已切到精致模式：SVG 折射（低配机会卡）'
              : '已切回自动：按实测帧率决定',
            'ok',
            2200
          );
        } catch (err) { toast(err.message, 'err'); }
      });
    }
    if ($('#btn-perf-rerun')) {
      $('#btn-perf-rerun').addEventListener('click', async () => {
        PERF.measured = false;
        updatePerfReadout();
        PERF.fps = await measureFps();
        PERF.measured = true;
        applyPerfMode();
        toast(`实测 ${PERF.fps} FPS`, 'info', 1800);
      });
    }
    $$('#preset-row [data-preset]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const preset = PRESETS[btn.dataset.preset];
        if (!preset) return;
        $('#set-base-url').value = preset.base;
        $('#set-model').value = preset.model;
        toast(`已填入 ${btn.textContent.trim()} 的默认配置`, 'info', 1800);
      });
    });

    $('#btn-save-ai').addEventListener('click', async () => {
      const keyValue = $('#set-key').value.trim();
      const patch = {
        ai_enabled: $('#set-ai-enabled').checked,
        ai_base_url: $('#set-base-url').value.trim(),
        ai_model: $('#set-model').value.trim(),
        ai_temperature: Number($('#set-temp').value),
        ai_timeout: Number($('#set-timeout').value) || 45,
      };
      // 只有在用户真的输入了新 Key 时才覆盖；掩码回传不会写库
      if (keyValue && !keyValue.includes('•')) patch.ai_api_key = keyValue;
      try {
        const data = await api.post('/api/settings', patch);
        state.settings = data.settings;
        updateAiPill();
        $('#use-ai').checked = !!data.settings.ai_enabled;
        fillSettings();
        toast('AI 设置已保存', 'ok');
      } catch (err) {
        toast(err.message, 'err');
      }
    });

    $('#btn-test-ai').addEventListener('click', async () => {
      const out = $('#ai-test-result');
      out.className = 'test-result';
      out.textContent = '测试中…';
      try {
        const data = await api.post('/api/ai/test', {
          ai_base_url: $('#set-base-url').value.trim(),
          ai_model: $('#set-model').value.trim(),
          ai_api_key: $('#set-key').value.trim().includes('•') ? '' : $('#set-key').value.trim(),
          ai_timeout: Number($('#set-timeout').value) || 45,
        });
        const result = data.result || {};
        out.textContent = result.message || '';
        out.className = 'test-result ' + (result.ok ? 'ok' : 'err');
      } catch (err) {
        out.textContent = err.message;
        out.className = 'test-result err';
      }
    });

    $('#btn-save-general').addEventListener('click', async () => {
      try {
        const data = await api.post('/api/settings', {
          theme: $('#set-theme').value,
          history_limit: Number($('#set-limit').value) || 200,
          auto_system_info: $('#set-sysinfo').checked,
        });
        state.settings = data.settings;
        applyTheme(data.settings.theme);
        toast('通用设置已保存', 'ok');
      } catch (err) {
        toast(err.message, 'err');
      }
    });

    const wipe = async () => {
      if (!confirm('确定清空全部分析历史？这个操作不能撤销。')) return;
      try {
        await api.del('/api/history');
        refreshCounts();
        loadHistory();
        toast('历史已清空', 'ok');
      } catch (err) {
        toast(err.message, 'err');
      }
    };
    $('#btn-wipe').addEventListener('click', wipe);
    $('#btn-his-clear').addEventListener('click', wipe);
  }

  /* ---------------------------------------------------------------- AI 状态 */
  function updateAiPill() {
    const enabled = !!state.settings.ai_enabled;
    const pill = $('#ai-pill');
    pill.classList.toggle('on', enabled);
    $('#ai-pill-text').textContent = enabled
      ? `AI 已连接 · ${state.settings.ai_model || '未配置模型'}`
      : 'AI 未启用 · 离线可用';
  }

  /* ---------------------------------------------------------------- 心跳 */
  // 后台服务靠它判断"窗口还开着吗"。页面一关，心跳停，服务自动退出，
  // 不会在任务管理器里留一个看不见的 pythonw。
  function startHeartbeat() {
    const beat = () => {
      fetch('/api/heartbeat', { method: 'POST', keepalive: true }).catch(() => {});
    };
    beat();
    setInterval(beat, 8000);
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') beat();
    });
  }

  /* ---------------------------------------------------------------- 系统工具 */
  const TOOL_GROUPS = [
    ['repair', '系统修复', '扫描并修复系统文件、磁盘、网络与更新组件。'],
    ['perf', '游戏与性能', '电源计划、游戏栏、全屏优化。改动都可以还原。'],
    ['update', 'Windows 更新', '暂停或恢复自动更新。彻底禁用要谨慎，恢复按钮就在旁边。'],
  ];

  let toolsLoaded = false;

  async function loadTools(force = false) {
    if (toolsLoaded && !force) return;
    const host = $('#sysops-groups');
    if (!host) return;
    host.innerHTML = `<div class="card settings-card"><div class="sk-line w60"></div><div class="sk-line w85"></div></div>`;
    try {
      const data = await api.get('/api/sysops/actions');
      toolsLoaded = true;
      renderTools(data.actions || [], data.status || {});
    } catch (err) {
      host.innerHTML = `<div class="card settings-card">
        <div class="evidence-row warn-row"><span class="dot"></span>
        <span><b>系统工具不可用</b> ${esc(err.message)}</span></div></div>`;
    }
  }

  function riskTag(action) {
    const bits = [];
    if (action.needs_admin) bits.push('<span class="tag admin">需要管理员</span>');
    if (action.risk === 'medium') bits.push('<span class="tag risk-medium">中等风险</span>');
    if (action.risk === 'high') bits.push('<span class="tag risk-high">高风险</span>');
    if (action.reversible) bits.push('<span class="tag ok">可还原</span>');
    if (action.duration_hint) bits.push(`<span class="tag">${esc(action.duration_hint)}</span>`);
    return bits.join('');
  }

  function renderTools(actions, status) {
    const host = $('#sysops-groups');
    if (!host) return;

    const adminNote = status.is_admin
      ? '<span class="tag ok">当前已提权</span>'
      : '<span class="tag">当前未提权 · 需要管理员的动作会弹 UAC</span>';

    let html = '';
    for (const [group, title, desc] of TOOL_GROUPS) {
      const items = actions.filter((a) => a.group === group);
      if (!items.length) continue;
      html += `
        <div class="card settings-card tool-group">
          <div class="card-head">
            <h3><svg class="ic"><use href="#i-gear"/></svg> ${esc(title)}</h3>
            ${adminNote}
          </div>
          <p class="line-sub" style="margin:-6px 0 14px">${esc(desc)}</p>
          <div class="action-grid">
            ${items.map((a) => `
              <div class="action-card" data-action="${esc(a.id)}">
                <div class="action-name">${esc(a.name)}</div>
                <div class="action-meta">${riskTag(a)}</div>
                <div class="action-desc">${esc(a.desc)}</div>
                <div class="action-output" id="out-${esc(a.id)}"></div>
                <div class="action-foot">
                  <button class="ghost tiny" data-run="${esc(a.id)}">
                    <svg class="ic"><use href="#i-arrow"/></svg>执行
                  </button>
                </div>
              </div>`).join('')}
          </div>
        </div>`;
    }
    host.innerHTML = html || '<div class="empty">没有可用的系统工具</div>';

    host.querySelectorAll('[data-run]').forEach((btn) => {
      btn.addEventListener('click', () => runAction(btn.dataset.run, btn));
    });
  }

  async function runAction(actionId, btn) {
    const out = document.getElementById(`out-${actionId}`);
    const card = btn.closest('.action-card');
    const name = card ? card.querySelector('.action-name').textContent.trim() : actionId;

    // 高风险动作二次确认
    const tagText = card ? card.querySelector('.action-meta').textContent : '';
    if (tagText.includes('高风险') && !confirm(`${name}\n\n这个动作会改动系统设置，确定执行吗？`)) return;

    btn.disabled = true;
    const oldLabel = btn.innerHTML;
    btn.innerHTML = '<svg class="ic"><use href="#i-refresh"/></svg>执行中…';
    if (out) {
      out.classList.add('show');
      out.classList.remove('err');
      out.textContent = '正在执行，需要管理员的动作会弹 UAC 授权框…';
    }
    try {
      const data = await api.post('/api/sysops/run', { action_id: actionId });
      const r = data.result || {};
      if (out) {
        const lines = [r.message || ''];
        if (r.notes && r.notes.length) lines.push(...r.notes.map((n) => '· ' + n));
        if (r.output) lines.push('', r.output);
        out.textContent = lines.join('\n').trim() || '已完成';
        out.classList.toggle('err', !r.ok);
      }
      toast(r.message || (r.ok ? '完成' : '执行失败'), r.ok ? 'ok' : 'err', 3200);
      if (r.ok && r.changed) loadTools(true);
    } catch (err) {
      if (out) {
        out.classList.add('show', 'err');
        out.textContent = err.message;
      }
      toast(err.message, 'err', 3200);
    } finally {
      btn.disabled = false;
      btn.innerHTML = oldLabel;
    }
  }

  async function runCrashScan() {
    const host = $('#crashscan-result');
    const btn = $('#btn-crashscan');
    if (!host || !btn) return;
    host.innerHTML = `<div class="sk-line w40"></div><div class="sk-line w85"></div><div class="sk-line w60"></div>`;
    btn.disabled = true;
    try {
      const data = await api.get('/api/crashscan?analyze=1');
      renderCrashScan(data);
    } catch (err) {
      host.innerHTML = `<div class="evidence-row warn-row"><span class="dot"></span><span><b>扫描失败</b> ${esc(err.message)}</span></div>`;
    } finally {
      btn.disabled = false;
    }
  }

  function renderCrashScan(data) {
    const host = $('#crashscan-result');
    if (!host) return;
    const dumps = data.dumps || [];
    const events = data.events || [];
    const byCode = data.by_code || [];
    const byEvent = data.by_event || [];

    const sevDot = (s) => `<span class="sev-dot ${esc(s || 'medium')}"></span>`;

    let html = `
      <div class="crash-summary">
        <div class="crash-stat"><div class="k">崩溃转储</div><div class="v">${dumps.length}</div></div>
        <div class="crash-stat"><div class="k">崩溃事件</div><div class="v">${events.length}</div></div>
        <div class="crash-stat"><div class="k">不同停止码</div><div class="v">${byCode.length}</div></div>
      </div>`;

    if (!dumps.length && !events.length) {
      html += `<div class="empty">没有找到崩溃记录，这台机器最近很干净。</div>`;
      host.innerHTML = html;
      return;
    }

    if (byCode.length) {
      html += `<div class="block-title">停止码汇总</div><div class="crash-list">`;
      for (const item of byCode.slice(0, 8)) {
        html += `<div class="crash-row">
          ${sevDot('critical')}
          <span class="code">${esc(item.code)}</span>
          <span class="title">${esc((item.titles || []).join(' / ') || '未识别')}</span>
          <span class="count">×${item.count}</span>
        </div>`;
      }
      html += `</div>`;
    }

    if (events.length) {
      html += `<div class="block-title" style="margin-top:16px">最近崩溃事件</div><div class="crash-list">`;
      for (const ev of events.slice(0, 10)) {
        html += `<div class="crash-row">
          ${sevDot(ev.id === 41 || ev.id === 1001 ? 'high' : 'medium')}
          <span class="code">${esc(ev.id)}</span>
          <span class="title">${esc(ev.time)} · ${esc(ev.provider)} · ${esc((ev.msg || '').slice(0, 60))}</span>
        </div>`;
      }
      html += `</div>`;
    }

    if (byEvent.length) {
      html += `<p class="fineprint" style="margin-top:12px">事件 ID 分布：` +
        byEvent.map((e) => `${esc(e.id)}×${e.count}`).join('、') + `</p>`;
    }
    html += `<p class="fineprint" style="margin-top:8px">${esc(data.security_note || '')}</p>`;
    host.innerHTML = html;
  }

  /* ---------------------------------------------------------------- 启动 */
  async function boot() {
    initTheme();
    startHeartbeat();

    let bootstrap = null;
    try {
      bootstrap = await api.get('/api/bootstrap');
    } catch (err) {
      toast('后端没响应，界面可能不完整', 'err', 4000);
    }

    if (bootstrap) {
      state.settings = bootstrap.settings || {};
      state.kbStats = bootstrap.kb || {};
      state.samples = bootstrap.samples || [];
      applyBootstrapMeta(bootstrap);
      // 只有用户显式选过具体主题时才覆盖系统偏好；'auto' 就跟随系统
      const hasLocalTheme = (() => {
        try { return !!localStorage.getItem('wet-theme'); } catch { return false; }
      })();
      if (!hasLocalTheme && (state.settings.theme === 'light' || state.settings.theme === 'dark')) {
        applyTheme(state.settings.theme);
      } else if (state.settings.theme === 'auto') {
        applyTheme(systemTheme(), false);
      }

      // 背景与配色：先用 bootstrap 带回来的信息立刻上色，再异步拉完整列表
      const bgInfo = bootstrap.background;
      if (bgInfo?.current) {
        BG.current = bgInfo.current.id;
        BG.currentUrl = bgInfo.current.url;
        BG.palette = bgInfo.current.palette || null;
      }
      refreshAccent();
      applyBackgroundState();
      renderPaletteHint();
      $('#use-ai').checked = !!state.settings.ai_enabled;
      updateAiPill();
      renderSamples();
      if (state.kbStats.errors?.length) {
        console.warn('知识库存在加载问题:', state.kbStats.errors);
      }
    }

    bindComposer();
    bindSettings();
    fillSettings();

    $$('.nav-item').forEach((btn) => btn.addEventListener('click', () => go(btn.dataset.view)));
    $('#btn-sys-refresh').addEventListener('click', () => loadSystem(true));
    if ($('#btn-crashscan')) $('#btn-crashscan').addEventListener('click', runCrashScan);
    if ($('#btn-tools-refresh')) $('#btn-tools-refresh').addEventListener('click', () => loadTools(true));

    $('#use-ai').addEventListener('change', async (event) => {
      const on = event.target.checked;
      if (on && !state.settings.ai_enabled) {
        toast('AI 还没配置好，去设置页填接口和 Key', 'info', 3000);
        go('settings');
        $('#set-ai-enabled').checked = true;
        $('#set-ai-enabled-label').textContent = '已启用';
        return;
      }
      event.target.checked = on;
    });

    let searchTimer = null;
    $('#kb-search').addEventListener('input', (event) => {
      clearTimeout(searchTimer);
      const value = event.target.value;
      searchTimer = setTimeout(() => renderKb(value), 120);
    });
    $('#his-search').addEventListener('input', () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(loadHistory, 200);
    });

    document.addEventListener('keydown', (event) => {
      const tag = document.activeElement?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (event.key === 't' || event.key === 'T') $('#btn-theme').click();
    });

    initPerf();
    window.addEventListener('resize', scheduleBake);
    loadSystem();
    loadBackgrounds();

    // 深链：#q=<报错内容> 或 #entry=<条目id>，用于分享一条具体分析
    handleDeepLink();
  }

  function handleDeepLink() {
    const hash = decodeURIComponent(String(location.hash || '')).replace(/^#/, '');
    if (!hash) return;
    const params = new URLSearchParams(hash);
    const query = params.get('q');
    const entry = params.get('entry');
    if (entry) {
      analyzeEntry(entry);
      return;
    }
    if (query) {
      const input = $('#input');
      if (input) {
        input.value = query;
        input.dispatchEvent(new Event('input'));
      }
      analyze(query);
    }
  }

  document.addEventListener('DOMContentLoaded', boot);
})();
