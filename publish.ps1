# Windows报错人话翻译器 —— 一键发布到 GitHub
#
# 用法（在项目根目录右键「使用 PowerShell 运行」，或终端里执行）：
#     .\publish.ps1
#
# 它会依次做完：
#   1. 确认 gh（GitHub CLI）在，没有就装
#   2. 没登录就弹一次浏览器授权
#   3. 创建仓库（已存在则跳过）
#   4. 提交并推送代码
#   5. 打包 exe，创建 Release 并上传附件
#
# 唯一需要你动手的地方：第 2 步浏览器里点一下「Authorize」，
# 以及第一次授权时把一次性设备码粘进去。

param(
    [string]$RepoName = "windows-error-translator",
    [string]$Tag = "v1.0.0",
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

function Write-Step($n, $text) {
    Write-Host ""
    Write-Host "[$n/5] $text" -ForegroundColor Cyan
}

function Find-Gh {
    $cmd = Get-Command gh -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in @(
        "$env:ProgramFiles\GitHub CLI\gh.exe",
        "${env:ProgramFiles(x86)}\GitHub CLI\gh.exe",
        "$env:LOCALAPPDATA\GitHubCLI\gh.exe"
    )) { if (Test-Path $p) { return $p } }
    return $null
}

$root = $PSScriptRoot
Set-Location $root

# ---------------------------------------------------------------- 1. gh
Write-Step 1 "检查 GitHub CLI"
$gh = Find-Gh
if (-not $gh) {
    Write-Host "  没有找到 gh，正在用 winget 安装…"
    winget install --id GitHub.cli --accept-source-agreements --accept-package-agreements --silent | Out-Null
    $gh = Find-Gh
    if (-not $gh) {
        Write-Host "  安装失败。请手动安装：winget install --id GitHub.cli" -ForegroundColor Red
        exit 1
    }
}
Write-Host "  gh: $gh"

# ---------------------------------------------------------------- 2. 登录
Write-Step 2 "检查 GitHub 登录状态"
& $gh auth status 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "  还没有登录，接下来会打开浏览器。" -ForegroundColor Yellow
    Write-Host "  请在浏览器里输入显示的一次性设备码，然后点 Authorize。" -ForegroundColor Yellow
    Write-Host ""
    & $gh auth login --hostname github.com --git-protocol https --web
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  登录失败，请重试：$gh auth login --web" -ForegroundColor Red
        exit 1
    }
} else {
    $who = (& $gh api user --jq .login) 2>$null
    Write-Host "  已登录: $who"
}

$owner = (& $gh api user --jq .login).Trim()
Write-Host "  账号: $owner"

# ---------------------------------------------------------------- 3. 仓库
Write-Step 3 "准备仓库 $owner/$RepoName"
& $gh repo view "$owner/$RepoName" 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "  仓库不存在，创建中…"
    & $gh repo create $RepoName --public `
        --description "把 Windows 报错翻译成人话：蓝屏 / 游戏闪退 / .NET 异常，离线知识库 + 本地诊断" `
        --source . --remote origin
    if ($LASTEXITCODE -ne 0) {
        Write-Host "  创建失败。可能是名字被占用，换个名字：" -ForegroundColor Red
        Write-Host "    .\publish.ps1 -RepoName 你的新名字" -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "  仓库已存在"
    git remote get-url origin 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        git remote add origin "https://github.com/$owner/$RepoName.git"
    }
}

# ---------------------------------------------------------------- 4. 推送
Write-Step 4 "提交并推送"
git add -A
$staged = (git diff --cached --name-only | Measure-Object).Count
if ($staged -gt 0) {
    git commit -m "chore: 发布前更新"
    Write-Host "  提交了 $staged 个文件的改动"
} else {
    Write-Host "  没有新改动"
}
git branch -M main
git push -u origin main
if ($LASTEXITCODE -ne 0) {
    Write-Host "  推送失败。检查网络，或用 gh auth login 重新授权。" -ForegroundColor Red
    exit 1
}
Write-Host "  已推送: https://github.com/$owner/$RepoName"

# ---------------------------------------------------------------- 5. Release
Write-Step 5 "打包并发布 $Tag"
$exe = Join-Path $root "dist\Windows报错人话翻译器.exe"
$portableDir = Join-Path $root "dist\Windows报错人话翻译器-便携版"
$zip = Join-Path $root "dist\便携版.zip"

if ($SkipBuild -and (Test-Path $exe)) {
    Write-Host "  跳过打包，用已有的 exe"
} else {
    Write-Host "  打包中（约 1-2 分钟）…"
    python build.py | Out-Null
}

if (-not (Test-Path $exe)) {
    Write-Host "  没找到 exe，Release 只发源码。可以先跑 python build.py" -ForegroundColor Yellow
}

if (Test-Path $portableDir) {
    if (Test-Path $zip) { Remove-Item $zip -Force }
    Compress-Archive -Path $portableDir -DestinationPath $zip -CompressionLevel Optimal
    Write-Host "  便携版已压缩: $([math]::Round((Get-Item $zip).Length/1MB,1)) MB"
}

$launcher = Join-Path $root "dist\启动-单文件版.bat"
$assets = @()
if (Test-Path $exe) { $assets += $exe }
if (Test-Path $zip) { $assets += $zip }
if (Test-Path $launcher) { $assets += $launcher }

& $gh release view $Tag 2>$null | Out-Null
$exists = ($LASTEXITCODE -eq 0)

if ($exists) {
    Write-Host "  Release $Tag 已存在，只补传附件"
    if ($assets.Count -gt 0) { & $gh release upload $Tag @assets --clobber }
} else {
    Write-Host "  创建 Release…"
    $notes = if (Test-Path "RELEASE_NOTES.md") { "RELEASE_NOTES.md" } else { $null }
    if ($assets.Count -gt 0) {
        if ($notes) {
            & $gh release create $Tag @assets --title "$Tag" --notes-file $notes
        } else {
            & $gh release create $Tag @assets --title "$Tag" --generate-notes
        }
    } else {
        & $gh release create $Tag --title "$Tag" --generate-notes
    }
}

Write-Host ""
Write-Host ("=" * 60) -ForegroundColor Green
Write-Host "  完成" -ForegroundColor Green
Write-Host "  仓库:    https://github.com/$owner/$RepoName"
Write-Host "  Release: https://github.com/$owner/$RepoName/releases/tag/$Tag"
Write-Host ("=" * 60) -ForegroundColor Green
