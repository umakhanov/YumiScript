@echo off
rem YumiScript: a window where the word yumiscript works.  Nothing is installed and nothing in Windows is changed: PATH is set for this window only.
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=%~dp0;%PATH%"
title YumiScript
type start.txt
cmd /k
