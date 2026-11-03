@echo off
setlocal EnableExtensions
chcp 65001 >nul
pushd "%~dp0" >nul 2>&1
if errorlevel 1 goto :path_error
if not defined LOCALAPPDATA goto :runtime_error
set "GT_VENV=%LOCALAPPDATA%\GameTranslator\venv-py312-x64"
if exist ".venv\Scripts\python.exe" set "GT_VENV=%CD%\.venv"
echo Game Translator - first-time setup
echo Requires Python 3.12 x64 and internet for downloads.
echo Python environment: "%GT_VENV%"
py -3.12 -c "import sys,struct; assert sys.version_info[:2] == (3,12) and struct.calcsize('P') == 8" >nul 2>&1
if errorlevel 1 goto :no_python
if not exist "%GT_VENV%\Scripts\python.exe" py -3.12 -m venv "%GT_VENV%"
if errorlevel 1 goto :failed
"%GT_VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -r "%CD%\requirements.txt"
if errorlevel 1 goto :failed
"%GT_VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check --no-deps -r "%CD%\requirements-capture.txt"
if errorlevel 1 goto :failed
"%GT_VENV%\Scripts\python.exe" -u "%CD%\setup_models.py"
if errorlevel 1 goto :failed
echo.
echo Setup complete. Run START.bat
set "GT_EXIT=0"
goto :finish
:no_python
echo.
echo Install Python 3.12 x64 from python.org first. Keep Python Launcher enabled.
echo Download: https://www.python.org/downloads/release/python-31210/
echo Then run SETUP.bat again.
set "GT_EXIT=1"
goto :finish
:failed
echo.
echo Setup failed. Copy the error above or send a screenshot.
echo Check README_RU.md for manual model installation.
set "GT_EXIT=1"
goto :finish
:finish
popd
pause
exit /b %GT_EXIT%
:runtime_error
echo Cannot locate the Windows user data folder. LOCALAPPDATA is missing.
set "GT_EXIT=1"
goto :finish
:path_error
echo Cannot open the project folder.
echo Copy the entire GameTranslator folder to C:\GameTranslator and try again.
pause
exit /b 1
