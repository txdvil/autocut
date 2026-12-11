@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Biasa: AutoCut.bat = dengan jendela hitam (berguna untuk melihat pesan error).
rem Tanpa jendela: klik dua kali AutoCut.vbs (memanggil file ini dengan --hidden).
call findpy.bat
if not defined PY (
  if /i "%~1"=="--hidden" exit /b 9
  echo [X] Python 3.10-3.13 tidak ditemukan. Jalankan install.bat dulu.
  pause
  exit /b 1
)
if /i "%~1"=="--hidden" goto hidden
%PY% app.py %*
if errorlevel 1 pause
exit /b 0

:hidden
rem pyw/pythonw = Python tanpa jendela konsol
set "PYW=%PY:py -=pyw -%"
if "%PY%"=="python" set "PYW=pythonw"
start "" %PYW% app.py --hidden
exit /b 0
