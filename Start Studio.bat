@echo off
cd /d "%~dp0"
python -c "import fastapi, uvicorn, faster_whisper, cv2, PIL, imageio_ffmpeg, multipart" >nul 2>&1
if errorlevel 1 (
  python -m pip install -r requirements.txt
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
python run.py
pause
