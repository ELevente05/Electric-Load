@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv || goto failed
)
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt || goto failed
.venv\Scripts\python.exe app.py
if errorlevel 1 goto failed
exit /b
:failed
echo Check Python 3.10+ and the messages above.
pause
exit /b 1
