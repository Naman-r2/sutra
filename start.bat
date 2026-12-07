@echo off
title Sutra
cd /d "%~dp0backend"
if not exist ".venv\Scripts\python.exe" (
  echo Creating the virtual environment...
  python -m venv .venv || goto fail
)
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, multipart, dotenv, pypdf, langgraph, langchain_groq" 2>nul
if errorlevel 1 (
  echo Installing packages. This happens only on the first run...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
)
if not exist ".pymupdf_tried" (
  echo Adding a better PDF reader, optional...
  ".venv\Scripts\python.exe" -m pip install pymupdf >nul 2>nul
  echo tried> .pymupdf_tried
)
if not exist ".voice_tried" (
  echo Adding natural reading voices, optional...
  ".venv\Scripts\python.exe" -m pip install edge-tts >nul 2>nul
  echo tried> .voice_tried
)
start "" /b cmd /c "timeout /t 4 >nul & start http://127.0.0.1:8000"
".venv\Scripts\python.exe" run.py
pause
exit /b
:fail
echo.
echo Something went wrong during setup. Copy the lines above and send them to Claude.
pause
