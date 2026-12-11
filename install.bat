@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Install AutoCut ===
call findpy.bat
if defined PY goto havepy

echo Python 3.12 belum ada (versi lain seperti 3.14/3.15 belum didukung Whisper).
echo Menginstall Python 3.12 lewat winget - versi Python lain tetap aman, tidak dihapus...
winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
echo.
echo ============================================================
echo  Selesai install Python 3.12. TUTUP jendela ini, lalu
echo  jalankan install.bat SEKALI LAGI.
echo.
echo  Kalau winget gagal: download Python 3.12 dari
echo  https://www.python.org/downloads/release/python-3128/
echo  (Windows installer 64-bit), centang "Add python.exe to PATH".
echo ============================================================
pause
exit /b 1

:havepy
echo Python dipakai: %PY%
%PY% --version
%PY% -m pip install --upgrade pip
%PY% -m pip install requests PyYAML yt-dlp
if errorlevel 1 (
  echo [X] Gagal install paket dasar.
  pause
  exit /b 1
)
%PY% -m pip install faster-whisper
if errorlevel 1 (
  echo.
  echo [!] faster-whisper gagal diinstall. AutoCut tetap bisa jalan kalau di config.yaml
  echo     kamu set  transcribe: engine: openai  (butuh API key OpenAI, ~$0.006/menit VO^)
  echo.
)
where ffmpeg >nul 2>nul
if not errorlevel 1 goto ffok
if exist "bin\ffmpeg.exe" goto ffok
echo.
echo FFmpeg belum ada. Mencoba install lewat winget...
winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
echo Kalau winget gagal: download ffmpeg dari https://www.gyan.dev/ffmpeg/builds/
echo lalu taruh ffmpeg.exe dan ffprobe.exe di folder bin\ di dalam folder AutoCut.
echo TUTUP dan buka lagi jendela ini setelah install FFmpeg.
:ffok
if not exist config.yaml copy config.example.yaml config.yaml >nul
echo.
echo Selesai. Klik dua kali AutoCut.vbs untuk membuka aplikasinya (tanpa jendela hitam).
echo AutoCut.bat tetap bisa dipakai kalau ingin melihat pesan error di jendela hitam.
pause
exit /b 0
