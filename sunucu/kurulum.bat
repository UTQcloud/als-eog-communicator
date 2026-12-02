@echo off
chcp 65001 >nul
rem ALS sunucusu kurulumu (bir kez). Python sanal ortami OneDrive DISINA kurulur:
rem TensorFlow ile ~1.5 GB tutar, buluta yuklenmesin.
set VENV=%USERPROFILE%\als_venv
set PY=
py -3.11 --version >nul 2>nul
if not errorlevel 1 set PY=py -3.11
if not defined PY (
  py -3.12 --version >nul 2>nul
  if not errorlevel 1 set PY=py -3.12
)
if not defined PY set PY=python
if not exist "%VENV%\Scripts\python.exe" (
  echo Sanal ortam olusturuluyor: %VENV% [%PY%]
  %PY% -m venv "%VENV%" || goto hata
)
"%VENV%\Scripts\python.exe" -m pip install --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt" || goto hata
echo.
echo Kurulum tamam. Sunucuyu baslatmak icin: baslat.bat
pause
exit /b 0
:hata
echo.
echo HATA: kurulum tamamlanamadi. Python 3.11 ya da 3.12 kurulu olmali (TensorFlow 3.14'u desteklemiyor).
pause
exit /b 1
