@echo off
setlocal EnableExtensions
chcp 65001 >nul
pushd "%~dp0" >nul 2>&1
if errorlevel 1 goto :path_error
if not defined LOCALAPPDATA goto :runtime_error
set "GT_VENV=%LOCALAPPDATA%\GameTranslator\venv-py312-x64"
if exist ".venv\Scripts\python.exe" set "GT_VENV=%CD%\.venv"
if not exist "%GT_VENV%\Scripts\python.exe" goto :not_ready
"%GT_VENV%\Scripts\python.exe" "%CD%\main.py"
set "GT_EXIT=%ERRORLEVEL%"
if not "%GT_EXIT%"=="0" goto :finish
popd
exit /b 0
:not_ready
echo Run SETUP.bat first.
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
