@echo off
REM Build the Windows executable of STEP Simplifier (Roany Romano)
REM Requirements: Python 3.12 64-bit (python.org) on Windows 10/11.
setlocal
cd /d "%~dp0\.."

if not exist .venv (
    py -3.12 -m venv .venv || python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install pyinstaller

pyinstaller packaging\stepsimplifier.spec --noconfirm --clean || goto :error

REM quick check of the frozen geometry stack
dist\STEPSimplifier\STEPSimplifier.exe --selftest || goto :error

powershell -Command "Compress-Archive -Force -Path dist\STEPSimplifier -DestinationPath dist\STEPSimplifier-windows-x64.zip"
echo.
echo Done: dist\STEPSimplifier\STEPSimplifier.exe  and  dist\STEPSimplifier-windows-x64.zip
echo (optional installer: open packaging\installer.iss with Inno Setup and press Compile)
exit /b 0

:error
echo BUILD FAILED
exit /b 1
