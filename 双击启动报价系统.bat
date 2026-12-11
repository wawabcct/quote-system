@echo off
if not exist "%~dp0dist\智能机加工报价系统\智能机加工报价系统.exe" (
  echo [错误] 未找到 "%~dp0dist\智能机加工报价系统\智能机加工报价系统.exe"
  pause
  exit /b 1
)
start "" "%~dp0dist\智能机加工报价系统\智能机加工报价系统.exe"
