@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
rem 电脑上别的 Python 留下的设置会让这里读错组件，只在这个窗口里清掉
set "PYTHONHOME="
set "PYTHONPATH="
title MindDesk

rem 免安装版自带 Python，放在 runtime 里；没有就找电脑上装的，建一个独立环境，不影响其他程序
set "BIN=runtime"
"runtime\python.exe" -c "import sys" >nul 2>nul || set "BIN=.venv\Scripts"
rem 建好环境以后，电脑上的 Python 又被卸载或升级过：旧环境已经不能用，重新建
if "%BIN%"==".venv\Scripts" if exist "%BIN%\python.exe" (
  "%BIN%\python.exe" -c "import sys" >nul 2>nul || rmdir /s /q .venv
)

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
if /i "%~1"=="uninstall" (
  "%BIN%\python.exe" -X utf8 run.py uninstall
  pause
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
