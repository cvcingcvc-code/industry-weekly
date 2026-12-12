#Requires -Version 5.1
<#
.SYNOPSIS
    注册 Windows 计划任务：每周一 08:00 自动为所有客户生成周报。
.DESCRIPTION
    本脚本会创建系统计划任务，属于对系统的持久化修改，而且 schtasks 注册到
    系统任务库通常需要管理员权限。它做的事只有一件：

        每周一 08:00 -> 调用 run.ps1 --client all -> 为每个客户生成一期周报

    不做其他任何系统改动，不写注册表、不改 PATH、不装服务。
    可用 schedule_remove.ps1 完全卸载。

    后台运行没有控制台，脚本会把本次执行的完整输出写到
        <DEV>\industry-weekly\logs\schedule-last.log
    便于失败时排查。

.PARAMETER TaskName
    计划任务名称，默认 IndustryWeeklyReport。

.PARAMETER DayOfWeek
    触发日，默认 MON（周一）。取值 MON/TUE/WED/THU/FRI/SAT/SUN。

.PARAMETER Time
    触发时间，24 小时制 HH:mm，默认 08:00。

.PARAMETER Client
    只跑指定客户；默认 all 表示 config/clients 下全部客户。

.PARAMETER Force
    任务已存在时先删除再重建。

.EXAMPLE
    .\schedule_install.ps1
    .\schedule_install.ps1 -Time 07:30
    .\schedule_install.ps1 -Client demo-manufacturing -Force
#>
[CmdletBinding()]
param(
    [string]$TaskName = "IndustryWeeklyReport",
    [ValidateSet("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")]
    [string]$DayOfWeek = "MON",
    [ValidatePattern('^\d{2}:\d{2}$')]
    [string]$Time = "08:00",
    [string]$Client = "all",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot

try {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
} catch { }

function Write-Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "    [OK] $msg" -ForegroundColor Green }
function Write-Warn2($msg){ Write-Host "    [!]  $msg" -ForegroundColor Yellow }
function Write-Err($msg)  { Write-Host "    [X]  $msg" -ForegroundColor Red }

$dayCn = @{MON='周一';TUE='周二';WED='周三';THU='周四';FRI='周五';SAT='周六';SUN='周日'}[$DayOfWeek]

Write-Host ""
Write-Host "======================================================" -ForegroundColor Yellow
Write-Host " 将要注册一个 Windows 计划任务" -ForegroundColor Yellow
Write-Host "======================================================" -ForegroundColor Yellow
Write-Host " 用途    : 每$dayCn $Time 自动生成行业舆情周报（客户：$Client）"
Write-Host " 动作    : 调用 run.ps1 --client $Client --week latest"
Write-Host " 日志    : logs\schedule-last.log"
Write-Host " 修改范围: 仅系统计划任务库中的一项；不写注册表、不改 PATH、不装服务"
Write-Host " 卸载    : .\schedule_remove.ps1 -TaskName $TaskName"
Write-Host " 权限    : 注册系统级计划任务需要管理员权限"
Write-Host ""

# ---------------------------------------------------------------- 前置检查
Write-Step "1/4 检查运行环境"
$DevRoot   = Split-Path $RepoRoot -Parent
$DriveRoot = Split-Path $DevRoot -Parent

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
    Write-Err "未找到虚拟环境，请先运行 .\install.ps1"
    exit 1
}
Write-Ok "虚拟环境：$venvPython"

$runner = Join-Path $RepoRoot "run.ps1"
if (-not (Test-Path $runner)) {
    Write-Err "缺少 run.ps1，无法注册任务"
    exit 1
}
Write-Ok "运行脚本：$runner"

$logDir = Join-Path $RepoRoot "logs"
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Force -Path $logDir | Out-Null }
Write-Ok "日志目录：$logDir"

# ---------------------------------------------------------------- 冲突检查
Write-Step "2/4 检查同名任务"
try {
    $existing = schtasks /Query /TN $TaskName /FO LIST 2>&1
    $exists = ($LASTEXITCODE -eq 0)
} catch {
    Write-Err "无法调用 schtasks：$($_.Exception.Message)"
    Write-Host ""
    Write-Host " 当前环境禁止 schtasks.exe。可选做法：" -ForegroundColor Yellow
    Write-Host "   1) 用「任务计划程序」图形界面手动创建，指向 run.ps1" -ForegroundColor Yellow
    Write-Host "   2) 用管理员 PowerShell 重跑本脚本" -ForegroundColor Yellow
    exit 1
}

if ($exists) {
    if ($Force) {
        Write-Warn2 "任务已存在，按 -Force 先删除再重建"
        schtasks /Delete /TN $TaskName /F | Out-Null
    } else {
        Write-Err "任务 $TaskName 已存在。加 -Force 覆盖，或先跑 .\schedule_remove.ps1"
        exit 1
    }
} else {
    Write-Ok "无同名任务"
}

# ---------------------------------------------------------------- 构造命令
Write-Step "3/4 注册计划任务"
# 后台运行没有控制台，用 cmd 把 stdout/stderr 都重定向到日志，便于失败排查。
$logPath = Join-Path $logDir "schedule-last.log"
$inner = "-NoProfile -ExecutionPolicy Bypass -File `"$runner`" --client $Client --week latest"
$taskCmd = "cmd /c powershell.exe $inner > `"$logPath`" 2>&1"

Write-Host "    任务名  : $TaskName"
Write-Host "    触发    : 每$dayCn $Time"
Write-Host "    命令行  : $taskCmd"
Write-Host "    日志    : $logPath"

$createArgs = @(
    "/Create",
    "/TN", $TaskName,
    "/TR", $taskCmd,
    "/SC", "WEEKLY",
    "/D", $DayOfWeek,
    "/ST", $Time,
    "/F"
)
$out = & schtasks @createArgs 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Err "注册失败：$out"
    Write-Host ""
    Write-Host " 若提示「拒绝访问」，说明需要管理员权限。请用管理员身份重跑：" -ForegroundColor Yellow
    Write-Host "    .\schedule_install.ps1" -ForegroundColor Yellow
    exit 1
}
Write-Ok "任务已注册"

# ---------------------------------------------------------------- 验证
Write-Step "4/4 回读任务配置"
$info = schtasks /Query /TN $TaskName /FO LIST /V 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Err "任务回读失败：$info"
    exit 1
}
$info | Where-Object {
    $_ -match '^(TaskName|Task To Run|Schedule Type|Start Time|Start Date|Days|Status|Next Run Time|Run As User|任务名|要运行的任务|计划类型|开始时间|开始日期|天|状态|下次运行时间|运行方式)'
} | ForEach-Object { Write-Host "    $_" }

Write-Host ""
Write-Host "======================================================" -ForegroundColor Green
Write-Host " 计划任务安装完成" -ForegroundColor Green
Write-Host "======================================================" -ForegroundColor Green
Write-Host " 立即试跑一次： schtasks /Run /TN $TaskName"
Write-Host " 查看输出    ： $logPath"
Write-Host " 查看产物    ： reports\<周目录>\<客户>\"
Write-Host " 卸载        ： .\schedule_remove.ps1 -TaskName $TaskName"
Write-Host ""
