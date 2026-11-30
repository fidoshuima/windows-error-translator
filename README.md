# Windows报错人话翻译器

**Windows Error Translator** · 把 `STOP: 0x0000000A` 这种东西翻译成人话。

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/dependencies-zero-4FD1A5?style=flat-square)](#零依赖)
[![License](https://img.shields.io/badge/license-MIT-7C6CFF?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4?style=flat-square&logo=windows&logoColor=white)](#)

> 开发者：**fidoshuima** · 全本地运行 · 不联网也能用 · 零第三方依赖

![浅色主题](docs/shot-bg-light.jpg)

---

## 这东西解决什么

Windows 的报错信息对普通人来说约等于乱码：

```
STOP: 0x0000000A (0x0000000000000008, 0x0000000000000002, 0x0000000000000000, 0xFFFFF80012345678)
```

- 微软官方文档写的是给内核工程师看的，看不懂；
- 搜索引擎给的是十年前的论坛帖，修法早失效了；
- 问大模型，它可能编一个不存在的注册表路径让你去删。

这个软件做的事情很简单：**把错误码拆开，查本地知识库，输出三句话——这是什么、要不要慌、现在点哪里。**

---

## 快速开始

### 方式一：双击

装好 Python 3.10+ 之后，直接双击 `启动.bat`。

会弹出一个独立窗口（没有地址栏、没有标签页），关掉窗口就是退出。

### 方式二：命令行

```powershell
python app.py
```

参数：

| 参数 | 作用 |
| --- | --- |
| `--port 8080` | 指定端口 |
| `--no-window` | 只起服务，不开窗口（想用浏览器访问时） |
| `--browser` | 强制用默认浏览器打开 |
| `--debug` | 打印后端日志 |

### 方式三：从源码

```powershell
git clone <this-repo>
cd windows-error-translator
python app.py
```

**没有 `pip install`。** 没有 requirements.txt。因为一个都不用装。

### 方式四：分发与安装（给别人用）

**只发一个压缩包**：`dist/WindowsErrorTranslator-Portable.zip`（约 15 MB）

用户解压后：

| 想要 | 双击 |
| --- | --- |
| 直接使用 | `启动.bat`（出错会显示错误）或 `WindowsErrorTranslator-Portable.exe` |
| 装到系统里（桌面快捷方式、控制面板可卸载） | `安装.bat` |
| 卸载 | `卸载.bat` |

**不要在分发里放"单文件 exe"或"Setup.exe"。** 这两类都是 PyInstaller 单文件格式，
启动时要先把自己解压到 `%TEMP%`。在策略受限、杀软拦截、临时目录被重定向的机器上，
这一步会失败并弹「Could not create temporary directory」——而且 windowed 模式下
用户往往连这个提示都看不到，表现就是"双击没反应"。

目录版（zip 里这套）不需要任何解压，所以不挑环境。安装动作也做进了程序本体
（`程序.exe --install`），用批处理调用，全程没有任何自解压环节。

### 方式五：自己打包成 exe

```powershell
python -m pip install pyinstaller
python build.py
```

产物两个，功能完全一样：

| 产物 | 体积 | 说明 |
| --- | --- | --- |
| `dist\Windows报错人话翻译器.exe` | 15 MB | 单文件，双击即用，不需要装 Python |
| `dist\Windows报错人话翻译器-便携版\` | 28 MB | 文件夹版，不用解压临时文件，启动更快 |

单文件版首次启动会把资源解压到 `%TEMP%`（1–2 秒）。
如果你的环境限制了临时目录写入（会报 `Could not create temporary directory`），用便携版。

打包后可以用自带的验证脚本确认产物没问题：

```powershell
python tools/verify_exe.py        # 默认测便携版
```

它会启动 exe、检查知识库条数、界面资源、分析接口、游戏报错识别，共 13 项。

想发到 GitHub 看 [docs/PUBLISH.md](docs/PUBLISH.md)，含 Release 附件上传的完整步骤。

**更省事的办法**：装好 GitHub CLI 之后，直接跑

```powershell
.\publish.ps1
```

它会自动完成：检查/安装 gh → 浏览器授权（只需点一次）→ 创建仓库 → 推送代码 → 打包 → 创建 Release 并上传 exe。
换个仓库名就加参数：`.\publish.ps1 -RepoName 新名字`。

---

## 能吃什么输入

| 输入 | 举例 |
| --- | --- |
| 蓝屏停止码 | `STOP: 0x0000000A`、`IRQL_NOT_LESS_OR_EQUAL` |
| Win32 错误码 | `5`、`0x80070005`、`拒绝访问` |
| HRESULT / .NET | `0x80040154`、`0x800F081F` |
| NTSTATUS | `0xC0000005`、`0xC000007B` |
| 事件日志 | `事件 41`、`Event ID 1000`、`Display 4101` |
| 崩溃转储 | 直接拖 `.dmp` / `.mdmp` / `.hdmp` 进来 |
| 事件日志文件 | 拖 `.evtx` 进来 |
| WER 报告 | 拖 `.wer` 进来 |
| **游戏引擎崩溃** | `LowLevelFatalError`、`UnityPlayer.dll`、`Fatal error!` |
| **图形 API 错误** | `DXGI_ERROR_DEVICE_REMOVED`、`0x887A0005`、`VK_ERROR_DEVICE_LOST` |
| **.NET 异常** | `System.DllNotFoundException`、`BadImageFormatException` |
| **反作弊 / 启动器** | `EasyAntiCheat`、`BattlEye`、`Application load error` |
| WER 应用崩溃 | `Faulting application name` + `Faulting module name` |
| 只给驱动名 | `nvlddmkm.sys 蓝屏了` |
| 一段自然语言 | 「游戏一进就闪退」「进游戏黑屏但有声音」 |

拖文件的时候会解析**转储头**，直接读出 bug check 码和四个参数，并从转储里捞出涉及的 `.sys` 驱动名——这是比截图更可靠的一手证据。

### 软件和游戏的报错单独处理

系统报错和游戏报错长得完全不一样：前者是错误码，后者往往是一段英文堆栈、
一个引擎标记、或者一句"闪退"就没了。所以抽取器里加了两套专用规则：

- **引擎标记**：`LowLevelFatalError` / `Fatal error!` / `Assertion failed` / `UnityPlayer.dll` / `Crash!!!`
- **图形与运行时**：`DXGI_ERROR_*` / `D3DERR_*` / `VK_ERROR_*` / `System.*Exception`
- **WER 字段**：`Faulting application name` 与 `Faulting module name`——这两个字段能直接回答"谁崩了"

而且**手册会跟着语境换**。同样是"崩了"，系统蓝屏给的是转储取证流程，游戏闪退给的是"验证文件完整性 → 补运行库 → 干净重装驱动 → 关叠加层"：

| 语境 | 命中的手册 |
| --- | --- |
| 引擎崩溃 / 图形 API / 游戏闪退 | 游戏闪退排查顺序 |
| 黑屏但有声音 | 全屏独占 / 刷新率 / HDR 排查 |
| 反作弊启动失败 | 测试模式 / 内核冲突 / 组件修复 |
| 普通软件崩溃（有故障模块） | 应用崩溃排查顺序 |

实测召回率（36 条真实报错样本，含中英文混排）：**35/36 = 97%**，
同时系统侧（蓝屏、Win32、事件日志）5/5 未受影响。

![游戏报错的分析结果](docs/shot-game-error.jpg)

### 做这块踩的三个坑

**坑一：`0x00000000` 不是错误码。** 游戏崩溃日志里满地都是
`reading address 0x00000000`（空指针），它会被当成代码去查，命中 Win32 的 `0`（ERROR_SUCCESS），
输出"操作成功"这种荒谬结论。现在空地址直接丢弃。

**坑二：关键词会把无关条目拉进来。** 用户贴一句"EasyAntiCheat 启动失败"，
关键词"启动失败"会撞上 `PROCESS1_INITIALIZATION_FAILED` 这条蓝屏记录。
现在的规则是：**只要输入里有引擎/启动器标记，就不允许"只靠关键词"下结论**，改走手册。

**坑三：跨库代码冲突。** 游戏库把 `DXGI_ERROR_DEVICE_RESET` 也列进了
"DEVICE_REMOVED"条目的 codes（作为同族变体）。用户查 RESET 时两条并列，
按 id 排序反而选中 REMOVED，答案就错了。
现在加载后会做一次冲突消解：**同一个代码只留给标题里就写着它的那条**，
并重建索引。

### 四种结论类型

软件会明确告诉你这次的结论是怎么来的，不假装什么都知道：

| 类型 | 什么时候出现 | 置信度 |
| --- | --- | --- |
| `matched` | 错误码/名称/模块精确命中知识库 | 85–98% |
| `driver` | 没错误码，但输入里有已知高故障率驱动名 | 72% |
| `symptom` | 只有症状描述，靠关键词推测 | ≤62% |
| `playbook` | 完全没命中，给对应的通用排查手册 | 50% |
| `generic` | 连手册都匹配不上，给标准排障顺序 | 15% |

界面上的小徽章会标出来「凭驱动名判断」「按症状推测」——**用户永远知道自己看到的结论有多可信。**

---

## 界面与启动方式

三种用法，按可靠性排序：

| 方式 | 命令 | 有液态玻璃 | 说明 |
| --- | --- | --- | --- |
| **原生窗口**（最稳） | `--ui native` | 否 | Tkinter 自绘，不启动浏览器，约 50MB 内存 |
| **浏览器标签页**（默认） | 双击即可 | **是** | 用系统默认浏览器打开本地页面，渲染最可靠 |
| 无地址栏窗口 | `--app-window` | **是** | 每次用全新临时 profile；低配机器冷启动要 20-40 秒，期间显示"正在启动"提示窗 |

为什么 `--app-window` 不作为默认：实测在部分机器上 Edge 的 `--app` 窗口会长时间空白
（新建 profile 初始化慢，或页面被策略挡住）。默认走系统浏览器，保证一定能看到界面。

**想要"像 App 的窗口 + 液态玻璃"**：用默认方式打开后，在 Edge 里点
「应用 → 将此站点作为应用安装」，它会被装成一个独立窗口，由浏览器自己管理，
绕开我们启动窗口的所有坑。

## 界面（网页版）

![带背景的主界面](docs/shot-bg-dark.jpg)

视觉语言取自 **Google Material 3**：胶囊控件、28px 大圆角、充足留白，去掉了紫色霓虹渐变那种“AI 味”。

### 背景图与自动配色

界面支持自定义背景图，默认用一张《王者荣耀》孙权的图。关键不是“能换图”，而是**换图之后配色会跟着变**：

- 从背景图里取**色相**（有彩度像素按饱和度加权的圆均值，不是平均色——游戏原画大面积纯黑，取平均永远是一坨灰）；
- 但**锁死明度和饱和度**：浅色主题 L=40%、深色主题 L=74%。所以无论原图多亮多暗，按钮和文字的对比度都在安全区。
  换句话说：**跟着背景变的是色相，不是可读性。**
- **蒙层强度按图算**：亮图压更深的黑、暗图加更少的白，让叠加后的底色落在固定亮度区间。

实测数据（默认孙权图）：

| | 浅色主题 | 深色主题 |
| --- | --- | --- |
| 取到的主色 | `#3C2D9F` | `#9E94E6` |
| 蒙层 | 白色 90% | 黑色 18% |
| 按钮文字对比度 | **9.64 : 1** | **6.98 : 1** |
| 正文对比度 | **15.65 : 1** | **14.58 : 1** |

WCAG AA 要求 4.5:1，全部远超。

按钮和面板是**液态玻璃**。这里要说清楚一件事：

### 液态玻璃 ≠ 磨砂

第一版我做错了：`blur(32px)` + 62~68% 不透明填充。那不叫液态玻璃，那叫毛玻璃——背景被糊成一团色块，什么都看不见。

真液态玻璃有三个特征，缺一个都不像：

| 特征 | 做法 | 效果 |
| --- | --- | --- |
| **中心清晰** | 模糊只有 1~2px | 能认出背后是什么画面 |
| **边缘折射** | 圆角 SDF → 斯涅尔定律 → `feDisplacementMap` | 背后画面在边缘被弯折、压缩、出现彩色镶边 |
| **体积感** | 四层内阴影（高光线 + 暗细线 + 内侧光带） | 看起来像一块有厚度的玻璃，不是一张纸 |

折射部分用的是开源库 **[VII-Cae/hyalite--liquid-glass](https://github.com/VII-Cae/hyalite--liquid-glass)**（MIT，v0.5.0），整包引入到 `ui/vendor/`。
它把「圆角矩形有符号距离场 + 玻璃厚度 + 折射率 n=1.5」算成一张位移图，
做成 SVG `<filter>`，再通过 `backdrop-filter: url(#…)` 让浏览器拿它扭曲**元素背后的画面**。

CSS 统一写成 `backdrop-filter: var(--hyalite, blur(6px))`：库不支持时 `--hyalite` 不会被写入，
自动退回普通模糊，界面不会坏。

详细声明见 [NOTICE.md](NOTICE.md)。

### 改造前后的数字

| | 改造前（磨砂） | 改造后（折射） |
| --- | --- | --- |
| 面板填充不透明度 | 0.46 ~ 0.68 | **0.16 ~ 0.40** |
| 中心模糊 | 32 ~ 40px | **1.2 ~ 1.6px** |
| 页面蒙层 | 0.90 | **0.46 / 0.71（深/浅）** |
| 边缘折射 | 无 | **`feDisplacementMap`** |

### 踩过的两个坑（都靠量出来）

**坑一：磨砂冒充玻璃。** `blur(32px)` + 62~68% 填充，背景被糊成一坨。

**坑二：嵌套 `backdrop-filter` 把面板压暗。** 这个问题更隐蔽——`.composer` 在 `.main` 里面，
而 `.main` 自己已经有 `backdrop-filter`。Chromium 里这构成嵌套 backdrop 根，
子层过滤的是父层"已经过滤过的"结果，亮度连乘。

实测数据（同一块输入卡区域的平均亮度）：

| 状态 | 亮度 |
| --- | --- |
| 周围背景 | 231 |
| 输入卡（有嵌套过滤） | **138** |
| 输入卡（去掉滤镜，仅填充） | 251 |
| 输入卡（只留滤镜，无填充） | **76** ← 工具条区域甚至掉到 4 |

也就是说：浅色主题下整块输入框成了界面上唯一的暗块，看上去就是"这输入框怎么是黑的"。

**解法：折射只做在最外层。** `.sidebar` 和 `.main` 是兄弟元素，互不嵌套，由它们做折射；
内层卡片改成半透明衬底，不再二次过滤。字面意思是玻璃只在"窗格"上，卡片是贴在玻璃上的纸。

修完之后：

| 区域 | 修前 | 修后 |
| --- | --- | --- |
| 输入框内部 | 135 | **240** |
| 输入框工具条 | 64 | **243** |
| 整块输入卡 | 111 | **239** |
| 整块主面板 | 130 | **232** |
| 整块侧栏 | 178 | **217** |

同时背景仍然透得过来（侧栏区域有/无背景的画面差异 32.4，主面板顶部 16.5），
对比度也没有塌：正文 **15.23 : 1**、主按钮 **8.03 : 1**、输入框占位符 5.6 : 1。

### 参数在哪调

`ui/app.js` 的 `glassOptions()`，按主题和元素类型分开：

```js
// 深色：厚玻璃（折射强，吸收也强，配深色底正好）
{ bevel: 46, thickness: 76, edgeW: 15, edge: 0.40, blur: 1.6, dispersion: 1.9, shade: 0.20 }
// 浅色：薄玻璃（只在边缘折射，内部保持明亮）
{ bevel: 26, thickness: 16, edgeW: 13, edge: 0.34, blur: 1.4, dispersion: 1.5, shade: 0.02 }
```

`thickness` 是关键：它同时控制折射强度和光吸收。**该库的默认值（59）是给"深色玻璃 + 亮背景"调的**，
照搬到浅色主题就会把界面压灰。

改完参数可以直接复验：

```powershell
python tools/check_theme.py docs/shot-bg-light.jpg      # 各区域亮度是否像"浅色"
python tools/analyze_glass.py A.png B.png                # 背景有没有透过来
python tools/profile_luma.py shot.png 700 1100 300 560   # 哪一条带子暗
```

### 液态玻璃：烘焙，而不是每帧重算

真折射靠 `backdrop-filter: url(#svg滤镜)`，浏览器每帧都要重新采样背后的画面。两个接近满屏的面板在核显上直接卡死。

但这个软件的**背景是一张静态图，面板位置也固定不动**——"折射后的画面"根本不会变。既然如此，算一次就够了：

```
圆角矩形 SDF → 边缘带位移采样 → 一次性画进 Canvas → 存成 dataURL
```

面板之后直接显示这张图，**运行期零成本**。实测数据：

| 指标 | 实时折射（旧） | 烘焙（现在） |
| --- | --- | --- |
| 运行期 `backdrop-filter` | `url(#hyalite-N)` | **`none`** |
| 运行期 SVG 滤镜数量 | 2 | **0** |
| 与原始画面的像素差 | — | 2.30（全图）/ 6.56（边缘，2.8×） |
| 每次重算耗时 | 每帧 | 一次约 30-60ms（仅尺寸/背景变化时） |

像素差集中在边缘（6.56 vs 全图 2.30），说明折射行为正确——中心清晰、边缘放大并带高光。

代价：改窗口大小、换背景图、切主题时要重算一次（防抖 220ms）。

实时折射（hyalite）仍然保留在设置里，作为"精致"档，想对比随时可以切。

### 性能分级（低配机器必看）

真液态玻璃用的是 **SVG 折射**（`feImage` + `feDisplacementMap`），效果最好，但它是**每帧重算一张位移图**。在核显上（比如 Intel UHD）跑两个接近全屏的面板，会直接把机器拖卡。

所以做了三档，**默认按实测帧率自动选**：

| 档位 | 用什么 | 适合 |
| --- | --- | --- |
| **液态玻璃（默认）** | 折射预烘焙成静态图，运行期零成本 | 所有机器，包括核显 |
| **均衡** | 普通 `backdrop-filter: blur(6px)` | 烘焙失败时的兜底 |
| **流畅** | 完全不用实时模糊 | 远程桌面、极端环境 |
| **精致** | 实时 SVG 折射（每帧重算） | 独显机器，想要最"活"的效果 |

自动判定门槛定得很保守：实测 **≥55 FPS** 才上精致，≥26 FPS 上均衡，否则流畅。
测量带超时兜底——窗口被节流、`requestAnimationFrame` 不回调时按 0 处理，直接走流畅档，
不会永远卡在"正在测帧率…"。设置页有「重测」按钮。

觉得还卡就直接锁「流畅」：界面依然好看，只是少了边缘折射。

顺手砍掉的两处无谓开销：

- `body::before` 上原来有一层 `blur(28px)`，作用在一块 130% 视口大小的元素上——
  径向渐变本身就是柔的，这层实时模糊纯亏
- 背景图模糊为 0 时不再挂 `filter`

![分析结果](docs/shot-bg-result.jpg)

### 功能

- **翻译**：粘报错 → 出结论卡（严重度左侧色条 + 置信度 + 一句话结论 + 原因 + 按省事程度排序的修复步骤，命令一键复制）
- **知识库**：本地全部条目可浏览、可搜索，点一下就能套用分析
- **历史**：本机 sqlite，随时可删
- **设置**：背景与配色、AI（可选）、主题、数据清理
- **关于**：设计取舍都写在里面

按 `T` 切换主题；`Ctrl + Enter` 直接翻译。

### 一个排版上的硬要求

所有含长内容的容器都必须能断行。`DRIVER_UNLOADED_WITHOUT_CANCELLING_PENDING_OPERATIONS` 这种 49 个字符连下划线的标识符，如果只写 `text-overflow: ellipsis`，`line-clamp` 是拦不住的——它会把卡片和整个网格一起撑宽。

所以 `.kb-title` / `.verdict-title` / `.cmd code` / `.raw-body` 全部强制：

```css
overflow-wrap: anywhere;
word-break: break-word;
min-width: 0;
```

`min-width: 0` 尤其关键：flex 和 grid 子项默认 `min-width: auto`，不给 0 的话上面两条也压不住撑宽。这一条是用自动化探针逐元素量 `scrollWidth` 之后才发现的。

### 关于内置壁纸的版权

内置的 10 张游戏壁纸（《王者荣耀》《原神》《崩坏：星穹铁道》《明日方舟》）来自公开搜索结果，**版权归各游戏厂商所有，仅为你本地个人使用而内置**。如果要公开分发这个软件，建议：
- 把 `ui/backgrounds/` 里的图换成自己的或有授权的素材，或
- 在仓库里只保留 `user-sunquan.jpg` 之外的占位图，让用户自己导入。

自己的图随时可以在设置页导入，导入时浏览器会本地取色，不需要联网。

---

## 工作原理

```
  输入（文本 / 转储 / 事件日志）
        │
        ▼
  extractors.py ── 信号抽取
        │  0x0000000A → hex:10
        │  IRQL_NOT_LESS_OR_EQUAL → name:IRQL_NOT_LESS_OR_EQUAL
        │  事件 41 → dec:41
        │  nvlddmkm.sys → 模块名
        ▼
  knowledge.py ── 语义 token 反查
        │  同一错误的不同写法落到同一个桶：
        │  0x0000000A / 0xa / 0xA → hex:10
        │  5 / 0x80070005 → 分开索引，各自命中正确的条目
        ▼
  analyzer.py ── 加权排序 + 组装
        │  代码命中 12 分、bug check 名 13 分、裸数字 4 分（弱信号）
        │  关键词与标签只做加成，不允许盖过精确代码
        ▼
  结论（严重度 / 置信度 / 一句话 / 原因 / 步骤 / 依据）
        │
        └─▶ ai.py（可选）── 只负责把这套结论讲得更顺口
```

### 为什么 AI 不做主导

大模型在 Windows 排障上的典型翻车是**编造具体路径和注册表项**。用户照着敲，可能把系统搞得更糟。

所以这里的分工是硬性的：

- 错误码识别、原因、修复步骤 → **本地规则引擎**，可复核、可测试、断网可用；
- AI 只拿已经确定的结论，被明确禁止新增错误码 / 驱动名 / 注册表路径，只做语气转换和结合本机环境的补充。

AI 挂了、Key 错了、断网了，软件功能一个不少，只是少了那段复述。

### 为什么要读本机环境

同一个 `0x0000007A`（内核数据入页错误），在一台八年机械盘的老机器上几乎一定是坏道，在一台新 NVMe 机器上更可能是内存或控制器驱动。

作为本地软件，它能读到系统版本、内存、磁盘、显卡驱动、最近的错误事件、Minidump 数量，把结论从「通用解释」变成「针对你这台机器」。在线问答永远拿不到这些。

---

## 零依赖

| 层 | 用什么 | 为什么 |
| --- | --- | --- |
| HTTP | `http.server.ThreadingHTTPServer` | 标准库够用，十年后还能跑 |
| 存储 | `sqlite3` | 同上，不用装 ORM |
| 抽取 / 解析 | `re` + `struct` | 转储头就固定偏移，不需要调试符号 |
| AI | `urllib.request` | 不需要 openai SDK |
| 窗口 | Edge / WebView2 `--app` 模式 | 不背 Electron 那 150MB 运行时 |
| 界面 | 原生 HTML/CSS/JS | 没有构建步骤，改完刷新就生效 |

---

## 配 AI（可选）

设置页填三样东西就行，支持任何 OpenAI 兼容端点：

| 服务 | 接口地址 | 模型 |
| --- | --- | --- |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| 本地 Ollama | `http://127.0.0.1:11434/v1` | `qwen2.5:7b` |
| LM Studio | `http://127.0.0.1:1234/v1` | `local-model` |

用 Ollama / LM Studio 的话连 Key 都不用填，全程不出本机。

---

## 系统工具

除了"翻译报错"，这一版还能直接动手修。工具页分三块，**每个动作都会写明是否需要管理员、有什么风险、能不能还原**。

### 本机崩溃体检

一次扫完 `C:\Windows\Minidump`、`%LOCALAPPDATA%\CrashDumps` 和事件日志里的崩溃记录，
按停止码汇总成"这台机器这段时间到底崩了几次、都是什么原因"。

在线问答做不到这件事——它拿不到你机器上的转储文件。

### 系统修复（9 个）

| 动作 | 说明 | 需要管理员 |
| --- | --- | --- |
| 扫描并修复系统文件 | `sfc /scannow` | 是 |
| 修复组件存储 | `DISM /RestoreHealth` | 是 |
| 只读检查磁盘错误 | `chkdsk /scan`（不改动） | 是 |
| 重置更新缓存 | 重命名 SoftwareDistribution | 是 |
| 清理临时文件 | 只删 7 天前的，跳过占用中 | 是 |
| 重置网络栈 | winsock + TCP/IP + DNS | 是 |
| 检查磁盘健康 | 读 SMART 温度/通电/错误计数 | 否 |
| 列出有问题的驱动 | 把设备管理器感叹号翻成中文原因 | 否 |
| 导出诊断报告 | 汇总成 Markdown 存桌面 | 否 |

### 游戏与性能（6 个）

电源计划切换/还原、关闭游戏栏与后台录制、关闭全屏优化（针对前台 exe）、查看显卡与刷新率。
改动都可以还原，注册表原值会先备份到 `sysops_backup.json`。

### Windows 更新（4 个）

「暂停 35 天」是最温和的做法（只写暂停到期时间，服务照常运行）；
「彻底关闭更新服务」会连带停掉安全补丁，标了高风险，旁边就是恢复按钮。

> 所有需要管理员的操作都走 `Start-Process -Verb RunAs`，一次 UAC 弹窗。
> 你点取消会明确告诉你"什么都没改动"，不会当成成功。

## 隐私

- 分析过程**不联网**；
- 历史记录存在 `%LOCALAPPDATA%\WindowsErrorTranslator\wet.db`；
- 服务只监听 `127.0.0.1`，外部访问不到；
- 只有你主动打开「AI 复述」并保存了 Key，文本才会发给你配置的那个接口。

崩溃转储和事件日志里常带主机名、路径、用户名——这也是它必须做成本地软件的原因。

---

## 目录结构

```
windows-error-translator/
├─ 启动.bat                 双击启动（源码模式，无控制台）
├─ 启动-调试.bat            带日志启动（源码模式）
├─ app.py                   启动器：起服务 + 拉起窗口
├─ build.py                 打包成 exe（单文件 + 便携版）
├─ core/
│  ├─ paths.py              资源路径解析（兼容源码运行与打包后运行）
│  ├─ knowledge.py          知识库加载、token 归一化、反查索引
│  ├─ extractors.py         信号抽取 + 转储头解析
│  ├─ analyzer.py           加权排序、结论组装、报告生成
│  ├─ ai.py                 OpenAI 兼容增强层（可选、可失败）
│  ├─ palette.py            从背景图推导配色（色相跟随 / 明度锁定）
│  ├─ backgrounds.py        内置与自定义背景图清单
│  ├─ store.py              sqlite 设置与历史
│  ├─ wininfo.py            本机快照（PowerShell + CIM）
│  └─ server.py             HTTP 路由与静态资源
├─ data/
│  ├─ kb_bsod.json          蓝屏停止码（65 条）
│  ├─ kb_win32.json         Win32 / HRESULT / NTSTATUS / 运行库（88 条）
│  ├─ kb_event.json         事件日志 ID / 硬件症状 / 应用崩溃（65 条）
│  ├─ kb_game.json          游戏引擎 / 反作弊 / 启动器 / 游戏症状（41 条）
│  ├─ kb_gfx.json           DirectX / DXGI / Vulkan / OpenGL（19 条）
│  ├─ kb_dotnet.json        .NET 异常 / 运行库缺失 / 应用崩溃（41 条）
│  ├─ kb_tips.json          排障手册 + 嫌疑驱动库
│  └─ backgrounds.json      背景图清单与调色板
├─ tools/
│  ├─ gen_bsod.py           蓝屏库生成器（含 bsod_a/b/c 三组数据）
│  ├─ make_icon.py          生成 exe 用的多尺寸 .ico
│  ├─ verify_exe.py         打包产物自检（启动 + 13 项检查）
│  ├─ compress_shots.py     压缩仓库截图
│  ├─ fetch_backgrounds.py  内置壁纸抓取筛选（开发期用）
│  ├─ prepare_backgrounds.py 查重、入库、批量取色（开发期用）
│  ├─ check_theme.py        按区域测截图亮度（判断"浅色像不像浅色"）
│  ├─ analyze_glass.py      有/无背景对照，量背景有没有透过来
│  └─ profile_luma.py       逐行扫亮度，定位哪条带子暗
├─ ui/
│  ├─ backgrounds/          内置背景图
│  ├─ vendor/
│  │  ├─ hyalite.js         液态玻璃折射（MIT，VII-Cae）
│  │  └─ LICENSE.hyalite    上游许可原文
│  └─ *.html/css/js         界面（原生，无构建）
├─ docs/                    截图
└─ tests/                   引擎单元测试（37 项）
```

知识库合计 **319 条**，索引 **1886 个**错误码写法，覆盖 13 个分类：

| 分类 | 条数 | 分类 | 条数 |
| --- | --- | --- | --- |
| 蓝屏 | 65 | 事件日志 | 38 |
| Win32 / HRESULT / NTSTATUS | 74 | 硬件 | 16 |
| **游戏引擎 / 反作弊 / 启动器** | **41** | **图形 API** | **19** |
| **.NET / 运行库** | **41** | 应用崩溃 | 7 |

第三方组件与素材的许可声明见 **[NOTICE.md](NOTICE.md)**。

开发期的 `tools/` 需要 Pillow（只用来批量处理内置图、取色，以及做玻璃透光的像素分析），**运行时完全不需要**：用户导入新图时由浏览器 Canvas 取色，算法和 `core/palette.py` 同构。

---

## 贡献知识库

不需要会写代码，往 JSON 里加条目就行。格式：

```json
{
  "id": "bsod-irql-not-less-or-equal",
  "category": "bsod",
  "title": "IRQL_NOT_LESS_OR_EQUAL",
  "codes": ["0x0000000A", "0xA", "IRQL_NOT_LESS_OR_EQUAL"],
  "severity": "critical",
  "plain": "某个驱动程序跑到不该跑的内存区域去了。",
  "meaning": "更详细的机制解释。",
  "causes": ["内存条不稳定", "驱动版本不匹配"],
  "fixes": [
    { "title": "先跑内存检测", "detail": "重启后自动运行。", "cmd": "mdsched.exe" }
  ],
  "keywords": ["内存", "驱动"],
  "tags": ["蓝屏"]
}
```

两条硬规矩：

1. `plain` 必须是**一句真正的大白话**，不超过 40 字，不能是术语复述；
2. `fixes` 按「先零成本排查，后需要管理员/拆机」排序。

改完跑测试，`plain` 为空的条目会被测出来：

```powershell
python -m unittest discover -s tests -t . -v
```

---

## 路线图

- [ ] 批量导入 `C:\Windows\Minidump` 整个目录
- [ ] 用 Debugging Tools 的 `!analyze -v` 输出做交叉验证（已装 SDK 时自动调用）
- [ ] 知识库条目社区投稿流程与自动校验 CI
- [ ] 导出 PDF 版排障报告
- [ ] 事件日志时间线视图（把蓝屏、驱动更新、系统更新叠在同一条轴上）

---

## 常见问题

**Q：双击 exe 弹「Could not create temporary directory」怎么办？**
A：单文件版启动时要先把自己解压到临时目录，它用的是 `%TEMP%`。有些机器上 `%TEMP%` 被重定向、被"优化"软件清空、或者干脆不可写，就会报这个。

三个解法，任选其一：

1. **用便携版**（最稳）。它不需要解压，实测在 `%TEMP%` 完全不可用的环境下依然 13/13 全部正常。
2. **用压缩包里附带的 `启动-单文件版.bat`**。它会先把自己所在目录下的 `_runtime_tmp` 设为临时目录，再启动 exe，绕开系统 `%TEMP%`。
3. 手动指一个可写的临时目录：
   ```powershell
   $env:TEMP = "$PWD\_tmp"; $env:TMP = $env:TEMP
   .\Windows报错人话翻译器.exe
   ```

**Q：双击 exe 什么都没发生？**
A：这是 v1.0.0 的 bug，v1.0.1 已修。原因是「页面心跳」看门狗：打包后 Edge 的 `--app` 窗口没接管、页面没加载、没有心跳，后台服务 2 分钟后把自己关了。现在的规则是——**从没收到过心跳就永不退出**，并且 12 秒没反应会自动用默认浏览器兜底打开。日志在 `%LOCALAPPDATA%\WindowsErrorTranslator\runtime.log`。

**Q：为什么还要留两个版本？**
A：单文件版给人"一个 exe"的干净感，代价是要解压；便携版解压过一次就好了，启动更快、更不挑环境。功能完全一样。

**Q：源码模式下双击 `启动.bat` 报一堆「不是内部或外部命令」？**
A：这是旧版本的问题，已经修好。原因值得记一笔：cmd.exe 按当前 OEM 代码页（简体中文是 936/GBK）解析 `.bat` 文件，如果文件里写了 UTF-8 中文，字节边界会错位，把后面的 `exit /b 0` 吃成 `xit /b 0`。现在 `.bat` 里**一个非 ASCII 字节都没有**，中文提示改用 `powershell -EncodedCommand <base64>` 输出，任何代码页下都不会乱。

**Q：双击了，但什么都没发生？**
A：先看日志：`%LOCALAPPDATA%\WindowsErrorTranslator\runtime.log`。
源码模式下用 `启动-调试.bat`，会保留控制台直接显示报错。

**Q：为什么后台有个 pythonw 在跑？关窗口会退出吗？**
A：会。页面每 8 秒发一次心跳，窗口关掉后心跳停止，30 秒内服务自动退出。之所以不用「浏览器进程是否存活」来判断，是因为 Edge 的 `--app` 启动进程经常把请求转交给已有浏览器实例后立刻退出——按进程判活会导致「窗口刚开，后台就自杀」。

**Q：为什么不用 Electron / Tauri？**
A：Electron 要背 150MB 运行时，Tauri 要装 Rust 工具链。这个软件的目标是「任何人下载下来双击就能用」，所以选了 Python 标准库 + 系统自带 WebView2。

**Q：识别不出来的错误码怎么办？**
A：说明它还没被收录。软件会给出一套通用排查顺序，你也可以按上面的格式把条目加进 `data/`。

**Q：能翻译 Linux / macOS 的错误吗？**
A：目前只做 Windows 内核与系统层。不做的原因是知识库的质量比覆盖面重要。测试里专门有一条断言：每条知识的 `plain` 字段不能为空——宁可少收，不许糊弄。

---

## 许可

MIT License · Copyright © 2026 **fidoshuima**

可以自由使用、修改、分发、商用，保留版权声明即可。

---

<p align="center">
  <sub>用 Python 写桌面软件，用大白话解释蓝屏。</sub><br />
  <sub><b>fidoshuima</b></sub>
</p>
