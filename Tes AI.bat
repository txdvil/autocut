@echo off
chcp 65001 >nul
cd /d "%~dp0"
call findpy.bat
if not defined PY (
  echo [X] Python 3.10-3.13 tidak ditemukan. Jalankan install.bat dulu.
  pause
  exit /b 1
)
set "CFG=config.yaml"
if not "%~1"=="" set "CFG=%~1"
%PY% autocut.py -c "%CFG%" --step test_ai
echo.
pause
