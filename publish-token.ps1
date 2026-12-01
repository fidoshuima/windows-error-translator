# 用 Personal Access Token 一键发布（不需要 gh、不需要设备码）
#
# 用法：
#   1. 打开 https://github.com/settings/tokens  ->  Generate new token (classic)
#      勾选 repo（如果仓库要放 Releases，还需要 workflow 可留空）
#   2. 复制 token，在项目根目录执行：
#        .\publish-token.ps1 -Token ghp_xxxxxxxx
#
# 它会：创建仓库（已存在则跳过）-> 推送代码 -> 创建 Release 并上传 zip
# 注意：token 会出现在命令行历史里，用完后建议到设置里删除该 token。

param(
    [Parameter(Mandatory = $true)][string]$Token,
    [string]$RepoName = "windows-error-translator",
    [string]$Tag = "v1.1.0",
    [string]$Visibility = "public"
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root

$ApiBase = "https://api.github.com"
$Headers = @{
    Authorization          = "Bearer $Token"
    Accept                 = "application/vnd.github+json"
    "X-GitHub-Api-Version" = "2022-11-28"
    "User-Agent"           = "wet-publisher"
}

function Invoke-GitHub {
    param([string]$Method, [string]$Path, $Body)
    $uri = "$ApiBase$Path"
    if ($null -ne $Body) {
        $json = $Body | ConvertTo-Json -Depth 6 -Compress
        return Invoke-RestMethod -Uri $uri -Method $Method -Headers $Headers -Body $json -ContentType "application/json"
    }
    return Invoke-RestMethod -Uri $uri -Method $Method -Headers $Headers
}

Write-Host "[1/5] 验证 token" -ForegroundColor Cyan
$me = Invoke-GitHub -Method Get -Path "/user"
$owner = $me.login
Write-Host "  账号：$owner"

Write-Host "[2/5] 准备仓库 $owner/$RepoName" -ForegroundColor Cyan
$repoExists = $true
try {
    Invoke-GitHub -Method Get -Path "/repos/$owner/$RepoName" | Out-Null
    Write-Host "  仓库已存在"
} catch {
    $repoExists = $false
}

if (-not $repoExists) {
    Write-Host "  创建中…"
    $body = @{
        name        = $RepoName
        description = "把 Windows 报错翻译成人话：蓝屏 / 游戏闪退 / .NET 异常，离线知识库 + 本地诊断"
        private     = ($Visibility -ne "public")
        has_issues  = $true
    }
    Invoke-GitHub -Method Post -Path "/user/repos" -Body $body | Out-Null
    Write-Host "  已创建"
}

Write-Host "[3/5] 配置 remote 并推送" -ForegroundColor Cyan
$remoteUrl = "https://$Token@github.com/$owner/$RepoName.git"
git remote remove origin 2>$null | Out-Null
git remote add origin $remoteUrl

git add -A
$staged = (git diff --cached --name-only | Measure-Object).Count
if ($staged -gt 0) {
    git commit -m "chore: 发布前更新" | Out-Null
    Write-Host "  提交了 $staged 个文件"
}
git branch -M main
git push -u origin main --force
if ($LASTEXITCODE -ne 0) {
    Write-Host "  推送失败" -ForegroundColor Red
    exit 1
}
Write-Host "  已推送：https://github.com/$owner/$RepoName"

Write-Host "[4/5] 准备发布产物" -ForegroundColor Cyan
$zip = Join-Path $root "dist\WindowsErrorTranslator-Portable.zip"
if (-not (Test-Path $zip)) {
    Write-Host "  打包中（约 2 分钟）…"
    python build.py | Out-Null
}
if (-not (Test-Path $zip)) {
    Write-Host "  没找到 zip，跳过 Release" -ForegroundColor Yellow
    exit 0
}
Write-Host ("  {0} ({1:N1} MB)" -f (Split-Path $zip -Leaf), ((Get-Item $zip).Length / 1MB))

Write-Host "[5/5] 创建 Release $Tag" -ForegroundColor Cyan
$releaseId = $null
try {
    $existing = Invoke-GitHub -Method Get -Path "/repos/$owner/$RepoName/releases/tags/$Tag"
    $releaseId = $existing.id
    Write-Host "  Release 已存在，改为补传附件"
} catch {
    $notes = ""
    if (Test-Path (Join-Path $root "RELEASE_NOTES.md")) {
        $notes = Get-Content (Join-Path $root "RELEASE_NOTES.md") -Raw -Encoding utf8
    }
    $body = @{
        tag_name = $Tag
        name     = $Tag
        body     = $notes
        draft    = $false
        prerelease = $false
    }
    $created = Invoke-GitHub -Method Post -Path "/repos/$owner/$RepoName/releases" -Body $body
    $releaseId = $created.id
    Write-Host "  已创建 Release #$releaseId"
}

# 上传附件（REST 需要二进制 PUT，用 Invoke-WebRequest）
$fileName = Split-Path $zip -Leaf
$uploadBase = "https://uploads.github.com/repos/$owner/$RepoName/releases/$releaseId/assets"
$query = "?name=" + [uri]::EscapeDataString($fileName)
try {
    Invoke-RestMethod -Uri ($uploadBase + $query) -Method Post -Headers $Headers -InFile $zip -ContentType "application/zip" | Out-Null
    Write-Host "  已上传 $fileName"
} catch {
    Write-Host "  上传失败：$($_.Exception.Message)" -ForegroundColor Yellow
    Write-Host "  可以手动到 Release 页面拖拽上传。" -ForegroundColor Yellow
}

Write-Host ""
Write-Host ("=" * 56) -ForegroundColor Green
Write-Host "  完成" -ForegroundColor Green
Write-Host "  仓库：   https://github.com/$owner/$RepoName"
Write-Host "  Release：https://github.com/$owner/$RepoName/releases/tag/$Tag"
Write-Host ("=" * 56) -ForegroundColor Green
Write-Host ""
Write-Host "  提醒：token 已写入 .git/config 的 remote 地址，发布后可执行" -ForegroundColor DarkGray
Write-Host "        git remote set-url origin https://github.com/$owner/$RepoName.git" -ForegroundColor DarkGray
