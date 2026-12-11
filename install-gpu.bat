@echo off
chcp 65001 >nul
cd /d "%~dp0"
call findpy.bat
if not defined PY (
  echo [X] Python tidak ditemukan. Jalankan install.bat dulu.
  pause
  exit /b 1
)
echo === Aktifkan GPU NVIDIA untuk Whisper ===
echo Mendownload library CUDA (cuBLAS + cuDNN), sekitar 1 GB. Cukup sekali.
%PY% -m pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
echo.
echo Selesai. Transkrip Whisper sekarang memakai GPU (jauh lebih cepat).
echo Kalau masih muncul "GPU error", update driver NVIDIA ke versi terbaru.
pause
