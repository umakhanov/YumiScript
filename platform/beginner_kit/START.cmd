@echo off
rem Five small tasks in YumiScript.  Nothing is installed, nothing is sent.
chcp 65001 >nul
cd /d "%~dp0"
title YumiScript
if not exist kit.yus (
  echo.
  echo   Snachala raspakuyte arhiv: pravoy knopkoy po yumiscript-beginner-windows.zip, "Izvlech vse". Potom zapustite START.cmd iz novoy papki.
  echo   Unpack the archive first: right button, "Extract All".
  echo.
  pause
  exit /b 1
)
set "PATH=%~dp0yumiscript;%PATH%"
set /p KIT_VERSION=<VERSION
set KIT_PACKED=1
set KIT_OPEN=notepad
set KIT_COPY=clip
python -c "print(1)" >nul 2>nul && set KIT_PYTHON=python
start "" first-day.html
yumiscript run kit.yus
if errorlevel 1 type stopped.txt
type end.txt
pause >nul
