# Build portable Windows folder with PyInstaller (--onedir)
# Usage: powershell -ExecutionPolicy Bypass -File .\build_win.ps1
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $root

$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "[ERROR] .venv not found, run setup.bat first" -ForegroundColor Red
    exit 1
}

Write-Host "[1/3] Check PyInstaller..." -ForegroundColor Cyan
& $py -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "  Installing PyInstaller..." -ForegroundColor Yellow
    & $py -m pip install -U pyinstaller
    if ($LASTEXITCODE -ne 0) { Write-Host "PyInstaller install failed" -ForegroundColor Red; exit 1 }
}

Write-Host "[2/3] Clean old output..." -ForegroundColor Cyan
if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
if (Test-Path "dist\QuoteSystem") { Remove-Item -Recurse -Force "dist\QuoteSystem" }

Write-Host "[3/3] PyInstaller build (first run 3-8 min)..." -ForegroundColor Cyan

$collectAll = @(
    "streamlit", "altair", "pyarrow", "pandas", "numpy", "PIL",
    "rapidocr", "onnxruntime", "pymupdf", "fitz",
    "openpyxl", "pydantic", "cv2", "yaml", "pyclipper", "shapely", "tqdm"
)
$hidden = @(
    "streamlit.web.cli",
    "streamlit.runtime.scriptrunner.magic_funcs",
    "onnxruntime.capi._pybind_state",
    "tkinter",
    "tkinter.filedialog"
)

$pyArgs = @(
    "-m", "PyInstaller",
    "--noconfirm", "--clean", "--onedir",
    "--name", "QuoteSystem",
    "--console",
    "--paths", ".",
    "--add-data", "app.py;.",
    "--add-data", "src;src",
    "--add-data", "config;config",
    "--add-data", "data\overrides.json;data"
)
foreach ($m in $collectAll) { $pyArgs += @("--collect-all", $m) }
foreach ($h in $hidden) { $pyArgs += @("--hidden-import", $h) }
$pyArgs += "launcher.py"

& $py @pyArgs
if ($LASTEXITCODE -ne 0) { Write-Host "Build failed" -ForegroundColor Red; exit $LASTEXITCODE }

$dist = Join-Path $root "dist\QuoteSystem"
Set-Content -Path (Join-Path $dist "portable.flag") -Value "portable" -Encoding ASCII
Copy-Item -Path (Join-Path $root "README.md") -Destination $dist -Force

Write-Host ""
Write-Host "DONE: $dist\QuoteSystem.exe" -ForegroundColor Green
Write-Host "Double-click to run, or zip dist\QuoteSystem to distribute." -ForegroundColor Green
