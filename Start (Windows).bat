@echo off
rem One-click launcher for Windows: double-click this file in File Explorer.
rem The first time, it downloads uv (which brings its own Python) into the .tools folder next to
rem this file. Nothing is installed anywhere else, so deleting this folder removes everything.
rem If uv is already installed on this PC, that copy is used instead.
setlocal
title BG3 save diff
cd /d "%~dp0"
set "UV_VERSION=0.13.15"

if exist "main.py" goto :find_uv
echo This launcher needs the rest of the project next to it.
echo.
echo If you opened it from inside the downloaded .zip file, extract the zip first:
echo right-click the .zip, choose "Extract All...", then open the extracted folder
echo and double-click "Start (Windows).bat" there.
goto :done

:find_uv
where uv >nul 2>nul && (set "UV=uv" & goto :run)

set "TOOLS=%CD%\.tools"
set "UV_INSTALL_DIR=%TOOLS%\uv"
set "UV_NO_MODIFY_PATH=1"
set "UV_PYTHON_INSTALL_DIR=%TOOLS%\python"
set "UV_CACHE_DIR=%TOOLS%\cache"
set "UV_PROJECT_ENVIRONMENT=%TOOLS%\venv"
set "UV=%UV_INSTALL_DIR%\uv.exe"
if exist "%UV%" goto :run

echo Setting things up. This only happens the first time and takes a minute or so...
echo.
powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/%UV_VERSION%/install.ps1 | iex"
if exist "%UV%" goto :run
echo.
echo Setup failed: couldn't download uv. Check your internet connection and try again.
goto :done

:run
"%UV%" run main.py %*

:done
echo.
pause
