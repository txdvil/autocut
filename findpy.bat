@echo off
rem Cari Python versi 3.10 - 3.13 (versi lebih baru belum didukung onnxruntime/faster-whisper)
set "PY="
for %%V in (3.12 3.13 3.11 3.10) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY=py -%%V"
  )
)
if defined PY exit /b 0
python -c "import sys; sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,13) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=python"
exit /b 0
