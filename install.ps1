#Requires -Version 5.1
<#
.SYNOPSIS
    industry-weekly 安装脚本（Windows）。自动选择剩余空间最大的非系统盘。
.DESCRIPTION
    - 自动选盘：排除 C 盘，取 Free 最大者，建 <盘根>\dev\industry-weekly 与 <盘根>\cache
    - 创建虚拟环境到 <盘根>\dev\.venv-industry-weekly（不在项目目录内，避免污染仓库）
    - pip / npm / playwright 缓存全部指向 <盘根>\cache
    - 安装依赖与 Playwright Chromium（PDF 渲染 + QA 抓正文都用它）
    - 不修改系统 PATH，不需要管理员权限
.EXAMPLE
    .\install.ps1
    .\install.ps1 -DevRoot E:\dev -SkipPlaywright
#>
[CmdletBinding()]
param(
    [string]$DevRoot = "",
    [switch]$SkipPlaywright,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot

function Write-Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "    [OK] $msg" -ForegroundColor Green }
function Write-Warn2($msg){ Write-Host "    [!]  $msg" -ForegroundColor Yellow }
function Write-Err($msg)  { Write-Host "    [X]  $msg" -ForegroundColor Red }

# ---------------------------------------------------------------- 选盘
function Select-DevDrive {
    $drives = Get-PSDrive -PSProvider FileSystem |
        Where-Object { $_.Free -gt 0 -and $_.Name -ne 'C' }
    if (-not $drives) { throw "找不到可用的非系统盘（C 盘被禁止使用）" }

    $best = $drives | Sort-Object -Property Free -Descending | Select-Object -First 1
    Write-Host ("    候选盘：" + (($drives | ForEach-Object {
        "$($_.Name): 剩余 $([math]::Round($_.Free/1GB,1))GB"
    }) -join " / "))
    Write-Host "    选中 $($best.Name): 剩余 $([math]::Round($best.Free/1GB,1))GB（最大）"
    return "$($best.Name):\dev"
}

Write-Step "1/6 检测环境"
Write-Host "    仓库路径：$RepoRoot"

if (-not $DevRoot) { $DevRoot = Select-DevDrive }
$DevRoot   = $DevRoot.TrimEnd('\')
$DriveRoot = Split-Path $DevRoot -Parent        # E:\dev -> E:\
$CacheRoot = Join-Path $DriveRoot "cache"       # E:\cache
$VenvDir   = Join-Path $DevRoot ".venv-industry-weekly"   # E:\dev\.venv-industry-weekly

Write-Host "    DEV   : $DevRoot"
Write-Host "    CACHE : $CacheRoot"
Write-Host "    VENV  : $VenvDir"

if ($DevRoot -match '^C:') {
    Write-Err "拒绝把项目装到 C 盘。请用 -DevRoot D:\dev 指定其他盘。"
    exit 1
}

# ---------------------------------------------------------------- 定位项目
Write-Step "2/6 定位项目目录"
$target = Join-Path $DevRoot "industry-weekly"
if ($RepoRoot.TrimEnd('\') -ne $target.TrimEnd('\')) {
    # 仓库已存在于目标位置时不做任何复制，避免覆盖用户改动
    if (Test-Path $target) {
        Write-Warn2 "目标目录已存在，将直接使用：$target"
    } else {
        Write-Host "    项目将从 $RepoRoot 复制到 $target"
        New-Item -ItemType Directory -Force -Path $target | Out-Null
        Copy-Item -Path (Join-Path $RepoRoot '*') -Destination $target -Recurse -Force
    }
    $RepoRoot = $target
}
Write-Ok "项目目录：$RepoRoot"

# ---------------------------------------------------------------- 缓存目录
Write-Step "3/6 建立缓存目录（全部在非系统盘）"
foreach ($sub in @("pip", "tmp", "playwright", "npm", "pyuser")) {
    $p = Join-Path $CacheRoot $sub
    New-Item -ItemType Directory -Force -Path $p | Out-Null
}
Write-Ok "缓存目录已就绪：$CacheRoot"

$env:PIP_CACHE_DIR = Join-Path $CacheRoot "pip"
$env:TMP = Join-Path $CacheRoot "tmp"
$env:TEMP = Join-Path $CacheRoot "tmp"
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $CacheRoot "playwright"
$env:PYTHONPYCACHEPREFIX = Join-Path $CacheRoot "pycache"

# ---------------------------------------------------------------- Python
Write-Step "4/6 创建虚拟环境并安装依赖"
$python = $null
foreach ($cand in @("py -3.13", "py -3.12", "py -3.11", "python")) {
    try {
        $exe = $cand.Split(' ')[0]
        $argl = if ($cand.Contains(' ')) { @($cand.Split(' ')[1], "-c", "import sys;print(sys.version_info[:2])") } else { @("-c", "import sys;print(sys.version_info[:2])") }
        $v = & $exe @argl 2>$null
        if ($LASTEXITCODE -eq 0 -and $v -match "\((3), (1[0-9])\)") {
            $python = $cand; break
        }
    } catch { continue }
}
if (-not $python) { Write-Err "未找到 Python 3.10+，请先安装 https://www.python.org/downloads/"; exit 1 }
Write-Ok "使用 $python"

if ($Force -and (Test-Path $VenvDir)) {
    Write-Warn2 "删除旧虚拟环境：$VenvDir"
    Remove-Item -Recurse -Force $VenvDir
}
if (-not (Test-Path $VenvDir)) {
    $pyExe = $python.Split(' ')[0]
    $pyArgs = if ($python.Contains(' ')) { @($python.Split(' ')[1]) } else { @() }
    & $pyExe @pyArgs -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { Write-Err "虚拟环境创建失败"; exit 1 }
}
$venvPython = Join-Path $VenvDir "Scripts\python.exe"
Write-Ok "虚拟环境：$venvPython"

& $venvPython -m pip install --upgrade pip --quiet
& $venvPython -m pip install -e "$RepoRoot[dev]" --quiet
if ($LASTEXITCODE -ne 0) { Write-Err "依赖安装失败"; exit 1 }
Write-Ok "依赖安装完成"

# ---------------------------------------------------------------- Playwright
Write-Step "5/6 安装 Playwright 浏览器"
if ($SkipPlaywright) {
    Write-Warn2 "已跳过。PDF 与 QA 抓正文将不可用，报告会提示原因。"
} else {
    & $venvPython -m pip install playwright --quiet
    & $venvPython -m playwright install chromium
    if ($LASTEXITCODE -ne 0) {
        Write-Warn2 "Chromium 下载失败（可能网络受限）。不影响 Markdown/HTML，PDF 会提示原因。"
    } else {
        Write-Ok "Chromium 已安装到 $env:PLAYWRIGHT_BROWSERS_PATH"
    }
}

# ---------------------------------------------------------------- .env
Write-Step "6/6 生成 .env 并自检"
$envFile = Join-Path $RepoRoot ".env"
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $RepoRoot ".env.example") $envFile
    $lines = Get-Content $envFile -Encoding UTF8
    $lines = $lines -replace '^IW_DEV_ROOT=.*', "IW_DEV_ROOT=$($DevRoot -replace '\\', '/')"
    $lines = $lines -replace '^IW_CACHE_ROOT=.*', "IW_CACHE_ROOT=$($CacheRoot -replace '\\', '/')"
    $lines | Set-Content $envFile -Encoding UTF8
    Write-Ok ".env 已生成（LLM key 留空，需要时手动填写）"
} else {
    Write-Warn2 ".env 已存在，保留原内容"
}

& $venvPython -m industry_weekly.cli doctor
if ($LASTEXITCODE -ne 0) { Write-Err "自检未通过"; exit 1 }

Write-Host ""
Write-Host "======================================================" -ForegroundColor Green
Write-Host " 安装完成" -ForegroundColor Green
Write-Host "======================================================" -ForegroundColor Green
Write-Host " 下一步："
Write-Host "   1) 填 .env 里的 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL（不填则用规则模式）"
Write-Host "   2) 生成一期： .\run.ps1 --client demo-manufacturing --week latest"
Write-Host "   3) 装定时任务（每周一 8:00，需要管理员）： .\schedule_install.ps1"
Write-Host ""
