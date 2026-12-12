# <DEV> 根（install.ps1 会按剩余空间自动选盘，这里只声明默认值）
$DevRoot = "E:\dev"
$CacheRoot = "E:\cache"
$RepoRoot = Join-Path $DevRoot "industry-weekly"
$VenvDir = Join-Path $DevRoot ".venv-industry-weekly"

Write-Host "DevRoot  : $DevRoot"
Write-Host "CacheRoot: $CacheRoot"
Write-Host "RepoRoot : $RepoRoot"
Write-Host "VenvDir  : $VenvDir"
