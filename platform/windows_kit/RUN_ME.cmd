@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
chcp 65001 >nul
title YumiScript
rem in plain letters: the Russian texts are not there, and an old code page would spoil them here
rem a double click inside the ZIP starts this file alone, without the rest of the kit
if not exist texts\hello.txt (
  echo.
  echo   Snachala raspakuyte arhiv: pravoy knopkoy po yumiscript-windows-kit.zip, "Izvlech vse". Potom zapustite RUN_ME.cmd iz novoy papki.
  echo   Unpack the archive first: right button, "Extract All".
  echo.
  pause
  exit /b 1
)
set R=YUMI_RESULT.txt
if exist work rmdir /s /q work
if exist YUMI_LINE.txt del YUMI_LINE.txt
mkdir work
type texts\hello.txt
echo YumiScript Windows kit > %R%
type KIT_ID >> %R%
ver >> %R%
echo CPU %PROCESSOR_ARCHITECTURE% %NUMBER_OF_PROCESSORS% >> %R%
set N=0
for %%P in (@@PROGRAMS@@) do (
  mkdir work\%%P.dir
  cd work\%%P.dir
  if exist ..\..\stdin\%%P.txt (
    ..\..\bin\%%P.exe @@ARGS@@ < ..\..\stdin\%%P.txt > ..\%%P.out 2> ..\%%P.err
  ) else (
    ..\..\bin\%%P.exe < nul > ..\%%P.out 2> ..\%%P.err
  )
  echo !ERRORLEVEL!> ..\%%P.code
  cd ..\..
  set /a N+=1
  <nul set /p "=.  !N!  "
)
echo.
type texts\compiler.txt
bin\yumic.exe build src/hello.yus -o work/hello_built_here.exe --profile=v3 --target=x86_64-windows > work\yumic.txt 2>&1
echo yumic exit !ERRORLEVEL! >> %R%
type work\yumic.txt >> %R%
if not "%1"=="auto" bin\kit_console.exe 2>> %R%
rem the judge writes %R% itself: nothing else may hold it open
bin\kit_check.exe %1 2> work\judge.txt
echo judge exit !ERRORLEVEL! >> %R%
type work\judge.txt >> %R%
if not exist YUMI_LINE.txt type texts\blocked.txt
echo.
if not "%1"=="auto" type texts\end.txt
if not "%1"=="auto" pause >nul
