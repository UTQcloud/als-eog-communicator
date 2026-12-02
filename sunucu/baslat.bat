@echo off
chcp 65001 >nul
rem ALS sunucusu + bakici paneli: http://localhost:5050
set VENV=%USERPROFILE%\als_venv
if not exist "%VENV%\Scripts\python.exe" (
  echo Once kurulum.bat calistirilmali.
  pause
  exit /b 1
)
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
"%VENV%\Scripts\python.exe" app.py
pause
