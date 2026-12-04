@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo  图纸智能报价系统 - 环境安装
echo ============================================

where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 Python，请先安装 Python 3.10+ 并勾选 Add to PATH
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] 创建虚拟环境...
  python -m venv .venv
)

echo [2/3] 安装依赖（首次约 5-10 分钟）...
".venv\Scripts\python.exe" -m pip install -U pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt

echo [3/3] 处理 OCR 推理后端...
rem rapidocr 会顺带安装 CPU 版 onnxruntime，这里移除以便 DirectML 生效
".venv\Scripts\python.exe" -m pip uninstall -y onnxruntime >nul 2>nul
".venv\Scripts\python.exe" -m pip install onnxruntime-directml --disable-pip-version-check

echo.
echo 安装完成。运行 启动.bat 打开界面，或运行 命令行报价.bat 批量处理。
pause
