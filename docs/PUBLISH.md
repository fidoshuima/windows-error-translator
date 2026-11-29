# 发布到 GitHub

从零开始，把项目推上去，再发一个带 exe 的 Release。全程只需要 Git（可选装 GitHub CLI）。

---

## 第 0 步：先决定一件事

`ui/backgrounds/` 里有 11 张游戏壁纸（《王者荣耀》《原神》《崩坏：星穹铁道》《明日方舟》），
**版权归各游戏厂商**。个人本地用没问题，但**公开发布在 GitHub 上属于再分发**。

两个选择，二选一：

**A. 保留（仓库设为 Private）**
别人看不到，自己也方便。适合暂时不想公开。

**B. 清掉游戏图，只留你自己的那张**（推荐，如果要开源）

```powershell
# 备份一下，万一以后想用
New-Item -ItemType Directory -Force ..\bg-backup | Out-Null
Copy-Item ui\backgrounds\anime-*.jpg, ui\backgrounds\wzry-*.jpg ..\bg-backup\

# 从仓库里移除
Remove-Item ui\backgrounds\anime-*.jpg, ui\backgrounds\wzry-*.jpg

# 从清单里也去掉这些条目
python - <<'PY'
import json, pathlib
p = pathlib.Path("data/backgrounds.json")
d = json.loads(p.read_text(encoding="utf-8"))
d["items"] = [i for i in d["items"] if not (i["file"].startswith("anime-") or i["file"].startswith("wzry-"))]
p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("保留", len(d["items"]), "张")
PY
```

这样默认背景仍是你的孙权图，用户可以在设置页导入自己的图（导入时浏览器本地取色，不需要联网）。

---

## 第 1 步：确认不会被提交的东西

`.gitignore` 已经配好，确认这几类**不进仓库**：

| 排除项 | 原因 |
| --- | --- |
| `dist/`、`build/` | 打包产物，应该放 Release 而不是源码树 |
| `*.db`、`window-profile/` | 本地历史与浏览器窗口配置 |
| `__pycache__/` | Python 字节码 |
| `_*.py`、`_dom*.html` | 调试脚本临时文件 |

检查一遍有没有敏感东西：

```powershell
git status --short
git check-ignore -v dist build 2>$null
```

---

## 第 2 步：初始化仓库并首次提交

```powershell
cd windows-error-translator

git init
git branch -M main

# 首次提交前建议配一下身份（只影响本仓库）
git config user.name  "fidoshuima"
git config user.email "你的邮箱@example.com"

git add -A
git commit -m "feat: Windows 报错人话翻译器 v1.0.0

- 离线知识库 319 条，索引 1886 种错误码写法
- 支持蓝屏 / Win32 / HRESULT / 事件日志 / 游戏引擎 / 图形 API / .NET
- 真实解析 .dmp 转储头，读出停止码与涉及的驱动
- 液态玻璃界面（hyalite 折射 + 背景图自动取色）
- 零第三方依赖，双击即用"
```

> **注意**：如果你在 `dist/` 里有 15MB 的 exe，不要 `git add` 它。
> `.gitignore` 已经排除 `dist/`，正常情况下不会被加进去。

---

## 第 3 步：在 GitHub 上建仓库

1. 打开 https://github.com/new
2. **Repository name** 填 `windows-error-translator`
3. **Description** 建议写：
   ```
   把 Windows 报错翻译成人话：蓝屏 / 游戏闪退 / .NET 异常，离线知识库 + 本地诊断
   ```
4. **不要**勾选 "Add a README file"（我们已经有 README 了，勾了会冲突）
5. 选择 **Public** 或 **Private**
6. 点 **Create repository**

---

## 第 4 步：推送

把下面 `你的用户名` 换成你的 GitHub 用户名：

```powershell
git remote add origin https://github.com/你的用户名/windows-error-translator.git
git push -u origin main
```

第一次推送会弹浏览器让你登录 GitHub，授权即可。

如果 `git push` 报 `remote: Support for password authentication was removed`，
说明你在用密码。改用 **Personal Access Token**：

1. https://github.com/settings/tokens → Generate new token (classic)
2. 勾选 `repo` 权限
3. 复制 token，在密码提示处**粘贴 token 而不是密码**

---

## 第 5 步：发 Release（带 exe）

exe 有 15MB，不适合直接提交到源码树，应该作为 **Release 附件**分发。

### 方式 A：网页操作（推荐，最直观）

1. 进仓库 → 右侧 **Releases** → **Create a new release**
2. **Choose a tag** 输入 `v1.0.0` → 点 **Create new tag**
3. **Release title** 填 `v1.0.0 · 首个版本`
4. **Describe this release** 贴：

```markdown
## 下载

- **Windows报错人话翻译器.exe**（15 MB）— 单文件版，双击即用，不需要装 Python
- **Windows报错人话翻译器-便携版.zip**（28 MB）— 解压即用，启动更快，适合单文件版报错的情况

> 两者功能完全一样。单文件版首次启动会解压到临时目录（1-2 秒），
> 如果你的电脑限制了临时目录，用便携版。

## 这版能做什么

- 粘报错 / 拖 `.dmp` 文件 → 出人话结论、严重度、置信度、按省事程度排序的修复步骤
- 本地知识库 **319 条**，索引 1886 种错误码写法，断网可用
- 覆盖：蓝屏停止码、Win32/HRESULT/NTSTATUS、事件日志、**游戏引擎崩溃**、**图形 API 报错**、**.NET 异常**
- 真实解析崩溃转储头，读出停止码和涉及的驱动
- 液态玻璃界面，背景图自动取色

## 已知限制

- 单文件版在限制 `%TEMP%` 写入的环境下会报 `Could not create temporary directory`，改用便携版
- 首次运行 Windows SmartScreen 可能提示"未知发布者"，点「更多信息 → 仍要运行」（exe 未做代码签名）
```

5. **Attach binaries**：把这两个文件拖进去
   - `dist\Windows报错人话翻译器.exe`
   - 先把便携版压成 zip：`Compress-Archive -Path "dist\Windows报错人话翻译器-便携版" -DestinationPath "dist\便携版.zip"`
6. 点 **Publish release**

### 方式 B：命令行（装了 GitHub CLI 的话）

```powershell
# 安装：winget install --id GitHub.cli -e
gh auth login

Compress-Archive -Path "dist\Windows报错人话翻译器-便携版" -DestinationPath "dist\便携版.zip" -Force

gh release create v1.0.0 `
  "dist\Windows报错人话翻译器.exe" `
  "dist\便携版.zip" `
  --title "v1.0.0 · 首个版本" `
  --notes-file RELEASE_NOTES.md
```

---

## 第 6 步：确认 README 里的徽章链接对得上

README 顶部的徽章是静态的，不用改。但如果你想让下载量/星标实时显示，可以加：

```markdown
![GitHub release](https://img.shields.io/github/v/release/你的用户名/windows-error-translator)
![GitHub stars](https://img.shields.io/github/stars/你的用户名/windows-error-translator)
```

---

## 以后怎么更新

```powershell
# 改完代码
git add -A
git commit -m "fix: 修正 xxx"
git push

# 出新版本
python build.py
gh release create v1.0.1 "dist\Windows报错人话翻译器.exe" --title "v1.0.1" --notes "修了什么"
```

---

## 常见问题

**Q：`git push` 卡住或超时？**
国内网络访问 GitHub 不稳，可以：
- 改用 SSH：`git remote set-url origin git@github.com:你的用户名/windows-error-translator.git`（需要先配 SSH key）
- 或开代理后设置：`git config --global http.proxy http://127.0.0.1:端口`

**Q：仓库太大了？**
主要是 `ui/backgrounds/`（约 5MB）和 `docs/` 里的截图（约 7MB）。
截图可以压小：`python -c "from PIL import Image; ..."`，或者干脆只留两张。

**Q：能不能自动构建 exe？**
可以，GitHub Actions 免费。在仓库里加 `.github/workflows/build.yml`：

```yaml
name: build
on:
  push:
    tags: ['v*']
jobs:
  build:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: '3.12' }
      - run: pip install pyinstaller
      - run: python build.py
      - uses: softprops/action-gh-release@v1
        with:
          files: |
            dist/Windows报错人话翻译器.exe
            dist/便携版.zip
```

这样以后只要打 tag，exe 会自动构建并挂到 Release 上。
