@echo off
chcp 65001 >nul
rem Toplanan kayitlarla modeli egitir ve en iyisini ..\cihaz\include\model.h dosyasina yazar.
rem Ornek: egit.bat --model cnn
set VENV=%USERPROFILE%\als_venv
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set TF_CPP_MIN_LOG_LEVEL=2
"%VENV%\Scripts\python.exe" egit.py %*
pause
