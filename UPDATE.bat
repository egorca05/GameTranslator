@echo off
setlocal EnableExtensions
chcp 65001 >nul
pushd "%~dp0" >nul 2>&1
if errorlevel 1 goto :path_error
if not defined LOCALAPPDATA goto :runtime_error
set "GT_VENV=%LOCALAPPDATA%\GameTranslator\venv-py312-x64"
if exist ".venv\Scripts\python.exe" set "GT_VENV=%CD%\.venv"
if not exist "%GT_VENV%\Scripts\python.exe" goto :missing
echo Game Translator 0.5 - update capture component only
echo Models and existing libraries will be kept.
"%GT_VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check --no-deps -r "%CD%\requirements-capture.txt"
if errorlevel 1 goto :failed
echo.
echo Update complete. Run START.bat
set "GT_EXIT=0"
goto :finish
:missing
echo Run SETUP.bat for the first installation.
set "GT_EXIT=1"
goto :finish
:failed
echo Update failed. Send the error above. Existing models are unchanged.
set "GT_EXIT=1"
goto :finish
:finish
popd
pause
exit /b %GT_EXIT%
:runtime_error
echo LOCALAPPDATA is missing. Open this file inside Windows.
set "GT_EXIT=1"
goto :finish
:path_error
echo Cannot open the folder. Copy GameTranslator to C:\GameTranslator.
pause
exit /b 1
