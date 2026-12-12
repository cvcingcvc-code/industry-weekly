#Requires -Version 5.1
<#
.SYNOPSIS
    C 盘占用审计：证明本项目没有把数据写到系统盘。
.DESCRIPTION
    这个脚本解决一个具体问题：本机后台程序（微信、飞书、各类日志）自身
    每小时就往 C 盘写 1GB 量级的数据，所以「C 盘 Used 有没有涨」这件事
    本身不能用来判断项目是否守规矩。

    于是做两件事：
      1) 记录/对比 C 盘绝对占用（作为背景参考，含后台噪音）
      2) 按「归属」归因基线之后写入的每个文件 —— 真正可证的是这一项

    归属判定只认本项目明确会写的路径：
      <DEV>\industry-weekly          仓库（报告、产物）
      <DEV>\.venv-industry-weekly    虚拟环境
      <CACHE>\*                      缓存（pip/npm/playwright/tmp）
      以及历史遗留的 C 盘 pip / npm / ms-playwright 缓存

.PARAMETER Baseline
    写入基线文件（默认 .audit\c-drive-baseline.json）。

.PARAMETER Compare
    读取基线并输出归因报告。

.EXAMPLE
    .\audit_c_drive.ps1 -Baseline
    .\audit_c_drive.ps1 -Compare
#>
[CmdletBinding()]
param(
    [switch]$Baseline,
    [switch]$Compare,
    [string]$BaselineFile = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
if (-not $BaselineFile) { $BaselineFile = Join-Path $RepoRoot ".audit\c-drive-baseline.json" }

$DevRoot   = Split-Path $RepoRoot -Parent
$DriveRoot = Split-Path $DevRoot -Parent
$CacheRoot = Join-Path $DriveRoot "cache"

# 本项目允许写入的路径（归一化后做前缀匹配）
$projectPaths = @(
    $RepoRoot,
    (Join-Path $DevRoot ".venv-industry-weekly"),
    $CacheRoot
)

function Get-CDriveUsed {
    $v = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='C:'"
    [pscustomobject]@{
        Size = [int64]$v.Size
        Free = [int64]$v.FreeSpace
        Used = [int64]($v.Size - $v.FreeSpace)
    }
}

function Test-IsProjectPath([string]$full) {
    $f = $full.ToLowerInvariant()
    foreach ($p in $projectPaths) {
        $pn = $p.ToLowerInvariant().TrimEnd('\')
        if ($f.StartsWith($pn + '\') -or $f -eq $pn) { return $true }
    }
    # 历史遗留：早期装依赖时还没设缓存变量，落到了 C 盘
    foreach ($legacy in @(
        'c:\users\' + $env:USERNAME.ToLower() + '\appdata\local\pip\',
        'c:\users\' + $env:USERNAME.ToLower() + '\appdata\local\npm-cache\',
        'c:\users\' + $env:USERNAME.ToLower() + '\appdata\local\ms-playwright\',
        'c:\users\' + $env:USERNAME.ToLower() + '\appdata\local\pycache\'
    )) {
        if ($f.StartsWith($legacy)) { return $true }
    }
    return $false
}

if ($Baseline -or -not $Compare) {
    $d = Get-CDriveUsed
    $dir = Split-Path $BaselineFile -Parent
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }

    $record = [pscustomobject]@{
        recorded_at = (Get-Date).ToString("o")
        c_size      = $d.Size
        c_free      = $d.Free
        c_used      = $d.Used
        c_used_gb   = [math]::Round($d.Used / 1GB, 2)
        dev_root    = $DevRoot
        cache_root  = $CacheRoot
        repo_root   = $RepoRoot
    }
    $record | ConvertTo-Json -Depth 4 | Set-Content -Path $BaselineFile -Encoding UTF8

    Write-Host ""
    Write-Host "基线已记录" -ForegroundColor Green
    Write-Host "  时间     : $($record.recorded_at)"
    Write-Host "  C 盘 Used: $($record.c_used) bytes ($($record.c_used_gb) GB)"
    Write-Host "  DEV      : $DevRoot"
    Write-Host "  CACHE    : $CacheRoot"
    Write-Host "  文件     : $BaselineFile"
    Write-Host ""
}

if ($Compare) {
    if (-not (Test-Path $BaselineFile)) {
        Write-Host "找不到基线文件：$BaselineFile，先跑 .\audit_c_drive.ps1 -Baseline" -ForegroundColor Red
        exit 1
    }
    $base = Get-Content $BaselineFile -Raw -Encoding UTF8 | ConvertFrom-Json
    $now = Get-CDriveUsed
    $baseTime = [datetime]::Parse($base.recorded_at)

    Write-Host ""
    Write-Host "================ C 盘占用审计 ================" -ForegroundColor Cyan
    Write-Host (" 基线时间   : {0}" -f $baseTime.ToString("yyyy-MM-dd HH:mm:ss"))
    Write-Host (" C 盘 Used  : 基线 {0:N2} GB -> 现在 {1:N2} GB" -f ($base.c_used/1GB), ($now.Used/1GB))
    $deltaMB = ($now.Used - $base.c_used) / 1MB
    Write-Host (" 净增长     : {0:N1} MB  （含所有后台程序）" -f $deltaMB)
    Write-Host ""

    Write-Host " 按归属归因基线之后写入的文件..." -ForegroundColor Cyan
    $files = Get-ChildItem "C:\Users\$env:USERNAME" -Recurse -File -Force -ErrorAction SilentlyContinue |
             Where-Object { $_.LastWriteTime -gt $baseTime }

    $projStat  = $files | Where-Object { Test-IsProjectPath $_.FullName } | Measure-Object Length -Sum
    $otherStat = $files | Where-Object { -not (Test-IsProjectPath $_.FullName) } | Measure-Object Length -Sum

    $projMB  = if ($projStat.Sum)  { $projStat.Sum / 1MB }  else { 0 }
    $otherMB = if ($otherStat.Sum) { $otherStat.Sum / 1MB } else { 0 }

    Write-Host ("   本项目写入   : {0,9:N2} MB  ({1} 个文件)" -f $projMB, $projStat.Count)
    Write-Host ("   其他程序写入 : {0,9:N2} MB  ({1} 个文件)" -f $otherMB, $otherStat.Count)
    Write-Host ""

    Write-Host " 其他程序 Top 6（与本项目无关，仅作背景说明）" -ForegroundColor DarkGray
    $files | Where-Object { -not (Test-IsProjectPath $_.FullName) } |
        Group-Object { $_.Directory.FullName } |
        ForEach-Object {
            [pscustomobject]@{
                MB  = [math]::Round((($_.Group | Measure-Object Length -Sum).Sum) / 1MB, 1)
                N   = $_.Count
                Dir = $_.Name
            }
        } | Sort-Object MB -Descending | Select-Object -First 6 |
        ForEach-Object { Write-Host ("   {0,8:N1} MB  {1}" -f $_.MB, $_.Dir) -ForegroundColor DarkGray }

    Write-Host ""
    Write-Host "==================== 结论 ====================" -ForegroundColor Cyan
    if ($projMB -lt 100) {
        Write-Host (" [通过] 本项目在 C 盘写入 {0:N2} MB，未超过 100MB 上限" -f $projMB) -ForegroundColor Green
        exit 0
    } else {
        Write-Host (" [未通过] 本项目在 C 盘写入 {0:N2} MB，超过 100MB" -f $projMB) -ForegroundColor Red
        Write-Host "         请检查是否有未指向 <CACHE> 的缓存路径。" -ForegroundColor Yellow
        exit 1
    }
}
