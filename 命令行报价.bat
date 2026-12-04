@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo 未找到虚拟环境，请先双击 setup.bat
  pause
  exit /b 1
)
set FOLDER=%~1
if "%FOLDER%"=="" set FOLDER=D:\MLLM - FDE练手项目\DX101A
".venv\Scripts\python.exe" cli.py --folder "%FOLDER%"
pause
