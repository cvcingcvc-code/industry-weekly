#Requires -Version 5.1
<#
.SYNOPSIS
    运行 industry-weekly 生成周报。
.EXAMPLE
    .\run.ps1 --client demo-manufacturing --week latest
    .\run.ps1 --client demo-textile --week 2026-W49 --no-qa
    .\run.ps1 --client demo-manufacturing --send --yes    # 真正发信（需先配 SMTP）
    .\run.ps1 doctor
    .\run.ps1 sources
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Args
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot

# Python 侧统一输出 UTF-8，而 Windows PowerShell 5.1 的控制台默认按 GBK 解码，
# 中文会变成乱码（「客户」-> 「瀹㈡埛」）。这里把控制台与管道编码都设为 UTF-8，
# 并让 Python 不要用 locale 编码写 stdout。
try {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    chcp 65001 > $null
} catch {
    # 无控制台（例如计划任务后台运行）时忽略
}
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

# 目录约定（与 install.ps1 / .env / paths.py 一致）：
#   仓库    <DEV>\industry-weekly
#   虚拟环境 <DEV>\.venv-industry-weekly
#   缓存    <盘根>\cache
$DevRoot   = Split-Path $RepoRoot -Parent
$DriveRoot = Split-Path $DevRoot -Parent
$CacheRoot = Join-Path $DriveRoot "cache"

$env:PIP_CACHE_DIR = Join-Path $CacheRoot "pip"
$env:TMP = Join-Path $CacheRoot "tmp"
$env:TEMP = Join-Path $CacheRoot "tmp"
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $CacheRoot "playwright"
$env:PYTHONPYCACHEPREFIX = Join-Path $CacheRoot "pycache"

# venv 探测：优先 IW_VENV_DIR，其次 <DEV>\.venv-industry-weekly，最后回退盘根目录
$venvCandidates = @(
    $env:IW_VENV_DIR
    (Join-Path $DevRoot ".venv-industry-weekly")
    (Join-Path $DriveRoot ".venv-industry-weekly")
) | Where-Object { $_ }

$venvPython = $null
foreach ($cand in $venvCandidates) {
    $exe = Join-Path $cand "Scripts\python.exe"
    if (Test-Path $exe) { $venvPython = $exe; break }
}
if (-not $venvPython) {
    Write-Host "未找到虚拟环境，已尝试：" -ForegroundColor Red
    foreach ($cand in $venvCandidates) { Write-Host "    $cand" -ForegroundColor Red }
    Write-Host "请先运行： .\install.ps1" -ForegroundColor Yellow
    exit 1
}

Push-Location $RepoRoot
try {
    if ($Args.Count -eq 0) {
        & $venvPython -m industry_weekly.cli --help
        exit $LASTEXITCODE
    }
    # 第一个参数是子命令时直接透传，否则默认补上 run
    $known = @("run", "qa", "doctor", "sources", "clients", "cost", "--help", "--version")
    if ($Args[0] -in $known) {
        & $venvPython -m industry_weekly.cli @Args
    } else {
        & $venvPython -m industry_weekly.cli run @Args
    }
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
