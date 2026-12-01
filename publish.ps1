# Windows报错人话翻译器 —— 一键发布到 GitHub
# 用法：在项目根目录执行  .\publish.ps1
# 需要先授权一次：gh auth login --web

param(
    [string]$RepoName = "windows-error-translator",
    [string]$Tag = "v1.1.0"
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root

function Find-Gh {
    $cmd = Get-Command gh -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in @("$env:ProgramFiles\GitHub CLI\gh.exe", "${env:ProgramFiles(x86)}\GitHub CLI\gh.exe")) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

Write-Host "[1/5] 检查 GitHub CLI" -ForegroundColor Cyan
$gh = Find-Gh
if (-not $gh) {
    Write-Host "  没装 gh，正在安装…"
    winget install --id GitHub.cli --accept-source-agreements --accept-package-agreements --silent | Out-Null
    $gh = Find-Gh
    if (-not $gh) { Write-Host "  安装失败：winget install --id GitHub.cli" -ForegroundColor Red; exit 1 }
}
Write-Host "  $gh"

Write-Host "[2/5] 检查登录状态" -ForegroundColor Cyan
& $gh auth status 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "  需要授权：接下来会打开浏览器，请复制一次性设备码并点 Authorize" -ForegroundColor Yellow
    & $gh auth login --hostname github.com --git-protocol https --web
    if ($LASTEXITCODE -ne 0) { Write-Host "  授权失败" -ForegroundColor Red; exit 1 }
}
$owner = (& $gh api user --jq .login).Trim()
Write-Host "  已登录：$owner"

Write-Host "[3/5] 准备仓库 $owner/$RepoName" -ForegroundColor Cyan
& $gh repo view "$owner/$RepoName" 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    & $gh repo create $RepoName --public `
        --description "把 Windows 报错翻译成人话：蓝屏 / 游戏闪退 / .NET 异常，离线知识库 + 本地诊断" `
        --source . --remote origin
    if ($LASTEXITCODE -ne 0) { Write-Host "  创建失败，可能重名：.\publish.ps1 -RepoName 新名字" -ForegroundColor Red; exit 1 }
} else {
    git remote get-url origin 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { git remote add origin "https://github.com/$owner/$RepoName.git" }
}

Write-Host "[4/5] 提交并推送" -ForegroundColor Cyan
git add -A
$staged = (git diff --cached --name-only | Measure-Object).Count
if ($staged -gt 0) { git commit -m "chore: 发布前更新" | Out-Null }
git branch -M main
git push -u origin main
if ($LASTEXITCODE -ne 0) { Write-Host "  推送失败，检查网络或用 gh auth login 重新授权" -ForegroundColor Red; exit 1 }
Write-Host "  已推送：https://github.com/$owner/$RepoName"

Write-Host "[5/5] 打包并发布 $Tag" -ForegroundColor Cyan
$zip = Join-Path $root "dist\WindowsErrorTranslator-Portable.zip"
if (-not (Test-Path $zip)) {
    Write-Host "  打包中（约 2 分钟）…"
    python build.py | Out-Null
}

$assets = @()
if (Test-Path $zip) {
    $assets += $zip
    Write-Host ("  产物：{0} ({1:N1} MB)" -f (Split-Path $zip -Leaf), ((Get-Item $zip).Length / 1MB))
} else {
    Write-Host "  没找到 zip，Release 只发源码" -ForegroundColor Yellow
}

& $gh release view $Tag 2>$null | Out-Null
if ($LASTEXITCODE -eq 0) {
    Write-Host "  Release 已存在，补传附件"
    if ($assets.Count -gt 0) { & $gh release upload $Tag @assets --clobber }
} else {
    $notes = if (Test-Path "RELEASE_NOTES.md") { "RELEASE_NOTES.md" } else { $null }
    if ($assets.Count -gt 0) {
        if ($notes) { & $gh release create $Tag @assets --title $Tag --notes-file $notes }
        else { & $gh release create $Tag @assets --title $Tag --generate-notes }
    } else {
        & $gh release create $Tag --title $Tag --generate-notes
    }
}

Write-Host ""
Write-Host ("=" * 58) -ForegroundColor Green
Write-Host "  完成" -ForegroundColor Green
Write-Host "  仓库：   https://github.com/$owner/$RepoName"
Write-Host "  Release：https://github.com/$owner/$RepoName/releases/tag/$Tag"
Write-Host ("=" * 58) -ForegroundColor Green
