#Requires -Version 5.1
<#
.SYNOPSIS
    卸载 industry-weekly 的 Windows 计划任务。
.DESCRIPTION
    只删除指定名称的计划任务，不动任何其他东西。需要管理员权限。
.EXAMPLE
    .\schedule_remove.ps1
    .\schedule_remove.ps1 -TaskName IndustryWeeklyReport
#>
[CmdletBinding()]
param(
    [string]$TaskName = "IndustryWeeklyReport"
)

$ErrorActionPreference = "Stop"

function Write-Ok($msg)   { Write-Host "    [OK] $msg" -ForegroundColor Green }
function Write-Warn2($msg){ Write-Host "    [!]  $msg" -ForegroundColor Yellow }
function Write-Err($msg)  { Write-Host "    [X]  $msg" -ForegroundColor Red }

Write-Host ""
Write-Host "将删除计划任务：$TaskName（只删这一项，不影响其他任务）" -ForegroundColor Yellow

$existing = schtasks /Query /TN $TaskName /FO LIST 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Warn2 "任务不存在，无需删除"
    exit 0
}

$out = & schtasks /Delete /TN $TaskName /F 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Err "删除失败：$out"
    Write-Host "如果提示「拒绝访问」，请用管理员 PowerShell 重跑。" -ForegroundColor Yellow
    exit 1
}
Write-Ok "已删除：$out"
