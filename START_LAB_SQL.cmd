@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" app.py
    goto end
)
for /d %%P in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
    if exist "%%~fP\python.exe" set "PYEXE=%%~fP\python.exe"
)
if defined PYEXE (
    "%PYEXE%" app.py
    goto end
)
py app.py
if errorlevel 1 python app.py
:end
pause
