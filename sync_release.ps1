# One-click release sync: build -> local deploy -> git commit/push -> tag -> GitHub Release
# Usage:
#   powershell -ExecutionPolicy Bypass -File .\sync_release.ps1 -Version v1.0.1
#   powershell -ExecutionPolicy Bypass -File .\sync_release.ps1 -SkipBuild -Version v1.0.1
param(
    [string]$Version = "",
    [switch]$SkipBuild
)

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
$localTarget = "D:\MLLM - FDE练手项目\报价系统"

if (-not $Version) { $Version = "v" + (Get-Date -Format "yyyy.MM.dd-HHmm") }
Write-Host "=== Release $Version ===" -ForegroundColor Cyan

# 1. Build
if (-not $SkipBuild) {
    Write-Host "[1/6] Build..." -ForegroundColor Cyan
    & powershell -ExecutionPolicy Bypass -File (Join-Path $root "build_win.ps1")
}
$exe = Join-Path $root "dist\QuoteSystem\QuoteSystem.exe"
if (-not (Test-Path $exe)) { Write-Host "BUILD MISSING: $exe" -ForegroundColor Red; exit 1 }

# Ensure portable marker in the built folder
Set-Content -Path (Join-Path $root "dist\QuoteSystem\portable.flag") -Value "portable" -Encoding ASCII

# 2. Zip (portable)
Write-Host "[2/6] Zip portable..." -ForegroundColor Cyan
$zip = Join-Path $root "dist\QuoteSystem_portable.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
tar -a -c -f $zip -C (Join-Path $root "dist") QuoteSystem
if (-not (Test-Path $zip)) { Write-Host "ZIP FAILED" -ForegroundColor Red; exit 1 }

# 3. Installer (Inno Setup)
Write-Host "[3/6] Build installer..." -ForegroundColor Cyan
$iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) {
    $iscc = (Get-ChildItem "C:\Program Files","C:\Program Files (x86)","$env:LOCALAPPDATA\Programs" -Recurse -Filter "ISCC.exe" -ErrorAction SilentlyContinue | Select-Object -First 1).FullName
}
if (-not $iscc) { Write-Host "ISCC not found (install Inno Setup)" -ForegroundColor Red; exit 1 }
& $iscc (Join-Path $root "installer\quote.iss")
$installer = Get-ChildItem (Join-Path $root "installer\output\*.exe") -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $installer) { Write-Host "INSTALLER FAILED" -ForegroundColor Red; exit 1 }

# 4. Deploy to local runnable folder (preserve user config/data)
Write-Host "[4/6] Deploy to $localTarget ..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force $localTarget | Out-Null
$src = Join-Path $root "dist\QuoteSystem"
$excludeDirs = @((Join-Path $src "config"), (Join-Path $src "data"))
robocopy $src $localTarget /E /IS /XD $excludeDirs /NFL /NDL /NJH /NJS /NP | Out-Null
$rc = $LASTEXITCODE
if ($rc -ge 8) { Write-Host "DEPLOY FAILED (robocopy exit $rc). Close QuoteSystem.exe and retry." -ForegroundColor Red; exit 1 }
Set-Content -Path (Join-Path $localTarget "portable.flag") -Value "portable" -Encoding ASCII

# 校验 exe 确实已刷新；robocopy 偶尔会因时间戳判断跳过
$srcExe = Get-Item (Join-Path $src "QuoteSystem.exe")
$dstExe = Get-Item (Join-Path $localTarget "QuoteSystem.exe") -ErrorAction SilentlyContinue
if (-not $dstExe -or $dstExe.LastWriteTime -lt $srcExe.LastWriteTime) {
    Write-Host "  exe not refreshed, retrying with Copy-Item..." -ForegroundColor Yellow
    Copy-Item (Join-Path $src "QuoteSystem.exe") (Join-Path $localTarget "QuoteSystem.exe") -Force
    robocopy $src $localTarget /E /IS /XD $excludeDirs /NFL /NDL /NJH /NJS /NP | Out-Null
}
$dstExe = Get-Item (Join-Path $localTarget "QuoteSystem.exe") -ErrorAction SilentlyContinue
if (-not $dstExe -or $dstExe.LastWriteTime -lt $srcExe.LastWriteTime) {
    Write-Host "DEPLOY FAILED: local exe is stale ($localTarget)" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path (Join-Path $localTarget "QuoteSystem.exe"))) { Write-Host "DEPLOY FAILED" -ForegroundColor Red; exit 1 }

# 5. Git commit + push + tag
Write-Host "[5/6] Git commit/push/tag..." -ForegroundColor Cyan
git add -A
$changes = git status --porcelain
if ($changes) { git commit -m "release $Version" }
git push
$tagExists = (git tag -l $Version)
if (-not $tagExists) {
    git tag $Version
    git push origin $Version
}

# 6. GitHub Release (upload assets)
# gh CLI does not handle non-ASCII asset filenames (uploads as default.exe),
# so upload an ASCII-named copy of the installer.
Write-Host "[6/6] GitHub Release..." -ForegroundColor Cyan
$installerAscii = Join-Path $root "dist\QuoteSystem_Setup.exe"
Copy-Item $installer.FullName $installerAscii -Force
$assets = @($zip, $installerAscii)
$notes = (git log -1 --pretty=%B)
$exists = & gh release view $Version 2>$null
if ($LASTEXITCODE -eq 0) {
    & gh release upload $Version @assets --clobber
    & gh release edit $Version --notes $notes
} else {
    & gh release create $Version --title $Version --notes $notes @assets
}

Write-Host ""
Write-Host "DONE: $Version" -ForegroundColor Green
Write-Host "Local: $localTarget\QuoteSystem.exe" -ForegroundColor Green
Write-Host "Repo:  $(git remote get-url origin)" -ForegroundColor Green
