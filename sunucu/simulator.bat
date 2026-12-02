@echo off
chcp 65001 >nul
rem Sanal ALS cihazi (donanim yokken deneme / sunum). Once baslat.bat ile sunucuyu ac.
rem Ornek: simulator.bat --senaryo acil
set VENV=%USERPROFILE%\als_venv
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
"%VENV%\Scripts\python.exe" cihaz_simulatoru.py %*
pause
