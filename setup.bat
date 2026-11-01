@echo off
setlocal
cd /d "%~dp0"

where ollama >nul 2>nul
if errorlevel 1 (
  echo Ollama isn't installed. Get it from https://ollama.com/download and run this again.
  pause & exit /b 1
)

echo Creating virtual environment...
py -3.11 -m venv .venv 2>nul || python -m venv .venv
if not exist .venv\Scripts\python.exe (
  echo Couldn't create a virtual environment. Install Python 3.11 from python.org and tick "Add to PATH".
  pause & exit /b 1
)
set PY=.venv\Scripts\python.exe

echo Installing packages...
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt || (echo Package install failed. & pause & exit /b 1)

echo Downloading wake-word model...
%PY% -c "import openwakeword.utils as u; u.download_models(model_names=['hey_jarvis'])"

echo Downloading speech-recognition model...
%PY% -c "import config; from faster_whisper import WhisperModel; WhisperModel(config.WHISPER_MODEL, device='cpu', compute_type='int8')"

echo Downloading the LLM (a few GB)...
for /f "delims=" %%m in ('%PY% -c "import config; print(config.MODEL)"') do ollama pull %%m

echo Adding a Jarvis icon to your desktop...
%PY% desktop_shortcut.py

echo.
echo Setup complete. Try:  run.bat --text   (type commands)   or   run.bat   (voice)
pause
