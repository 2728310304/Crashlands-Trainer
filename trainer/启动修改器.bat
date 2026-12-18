@echo off
rem Crashlands 修改器 —— 带控制台启动（出错时能看到报错信息）
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo 没有找到 python.exe，请先安装 Python 3 并勾选 Add to PATH。
  pause
  exit /b 1
)
python cl_trainer.py
if errorlevel 1 (
  echo.
  echo 修改器异常退出，错误信息见上方。
  pause
)
