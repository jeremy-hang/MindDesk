@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
title MindDesk

rem 免安装版自带 Python，放在 runtime 里；没有就找电脑上装的，建一个独立环境，不影响其他程序
set "BIN=runtime"
if not exist "runtime\python.exe" set "BIN=.venv\Scripts"

set "PY="
if not exist "%BIN%\python.exe" (
  for %%C in ("py -3" "python" "python3") do (
    if not defined PY (
      %%~C -c "import sys;sys.exit(sys.version_info<(3,9))" >nul 2>nul && set "PY=%%~C"
    )
  )
)
if not exist "%BIN%\python.exe" if not defined PY (
  echo 没有找到 Python 3.9 或更高版本。
  echo 请到 https://www.python.org/downloads/ 下载安装，安装时勾选 "Add python.exe to PATH"，然后重新双击这个文件。
  start "" "https://www.python.org/downloads/"
  pause
  exit /b 1
)
if not exist "%BIN%\python.exe" (
  echo 第一次运行，正在准备，大约需要一两分钟……
  %PY% -m venv .venv || goto :fail
)

fc /b requirements.txt "%BIN%\installed.txt" >nul 2>nul
if errorlevel 1 (
  echo 正在安装组件……
  "%BIN%\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || goto :fail
  copy /y requirements.txt "%BIN%\installed.txt" >nul
)
if /i "%~1"=="demo" (
  "%BIN%\python.exe" -X utf8 run.py demo %2
  exit /b
)
"%BIN%\python.exe" -X utf8 run.py toggle
timeout /t 4 >nul
exit /b 0

:fail
echo.
echo 没有准备成功，请检查网络后重新双击。
pause
exit /b 1
