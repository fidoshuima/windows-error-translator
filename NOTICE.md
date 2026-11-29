# 第三方组件与素材声明

本项目自身代码以 MIT 协议发布（见 `LICENSE`）。以下组件与素材来自第三方，
按各自许可使用。**版权归原作者所有。**

---

## 1. hyalite —— 真实折射的液态玻璃

- **项目**：VII-Cae/hyalite--liquid-glass
- **仓库**：https://github.com/VII-Cae/hyalite--liquid-glass
- **版本**：v0.5.0
- **许可**：MIT License，Copyright (c) 2026 VII-Cae (VII)
- **引入位置**：`ui/vendor/hyalite.js`（原样引入，未修改逻辑）
- **完整许可文本**：`ui/vendor/LICENSE.hyalite`

### 它做了什么

界面的「液态玻璃」效果基于它。核心思路是：

> 圆角矩形 SDF → 斯涅尔定律 → 一个 `feDisplacementMap`

具体地，它用有符号距离场（SDF）算出元素每个像素到边缘的距离，
按玻璃厚度、斜面宽度和折射率（n=1.5）折算出位移方向和强度，
把这张位移图编码成一张 `feImage`，再写进 SVG 的 `<filter>`；
最后通过 `backdrop-filter: url(#filter)` 让浏览器拿这个滤镜去扭曲**元素背后的画面**。

于是玻璃中心保持清晰，边缘把背后的世界「吸」进来并压缩成一条彩边，
同时用四层内阴影描出高光边——这是玻璃的体积感来源，也是它和普通模糊（磨砂）的区别。

### 本项目的使用方式

- 通过 `Hyalite.attach(el, opts)` 挂到侧栏、主面板、输入区、结论卡和主按钮上；
- 参数在 `ui/app.js` 的 `GLASS_TARGETS` 里按元素类型分别调（大面板用厚玻璃，按钮用薄玻璃）；
- CSS 里统一写成 `backdrop-filter: var(--hyalite, blur(Npx))`，
  所以浏览器不支持时自动退回普通模糊，界面不会坏。

### 为什么是整包引入而不是自己实现

它已经处理了大量工程细节：地图尺寸分桶缓存（≤2% 每边）、
大元素降采样（`MAX_MAP_PX`）、ResizeObserver 驱动的重建节流、
色散（dispersion）补偿最近邻采样的阶梯感、
macOS 减少动态效果偏好、不支持时的兜底写入等。
这些加起来 800 多行，重写一遍只会更差，所以按 MIT 协议整包引入并在此声明。

---

## 2. 内置背景图

`ui/backgrounds/` 下的 11 张游戏壁纸（《王者荣耀》《原神》《崩坏：星穹铁道》《明日方舟》）
来自公开搜索结果，**版权归各游戏厂商（腾讯天美 / miHoYo / Hypergryph 等）所有**。

- 用途：仅供本地个人使用，作为软件默认背景
- 来源 URL 记录在 `data/backgrounds.json` 的 `source` 字段里
- **如果要公开分发本软件，请先替换掉这些图片**，或改为让用户自行导入

`user-sunquan.jpg` 来自用户本人提供的图片（`D:\111.jpg`）。

用户自己导入的图片存放在
`%LOCALAPPDATA%\WindowsErrorTranslator\backgrounds\`，
不进入代码仓库，也不会上传。

---

## 3. 字体

界面使用系统字体栈，**未打包任何字体文件**：
`Google Sans Text / Google Sans / Segoe UI Variable / Segoe UI / Microsoft YaHei UI / PingFang SC`。
Google Sans 与 Segoe UI 分别属于 Google 与 Microsoft，本项目不附带其字体文件，
仅在用户系统已安装时优先使用。

---

## 4. 知识库内容

`data/kb_*.json` 里的错误码说明、原因与修复步骤，由本项目作者（fidoshuima）整理撰写，
参考的是微软公开文档、Windows 自身的事件描述以及常见的排障经验。
其中的命令均来自 Windows 内置工具（SFC / DISM / chkdsk / verifier 等），
不包含任何第三方工具的专有内容。
