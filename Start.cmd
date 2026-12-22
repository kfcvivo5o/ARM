@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
set "OPT="
if /I "%~1"=="--setup" set "OPT=--setup"
if /I "%~1"=="--check" set "OPT=--check"
if /I "%~1"=="--prepare" set "OPT=--prepare"
call :findpython
if defined PY goto run
if "%OPT%"=="--check" exit /b 2
echo Installing Python 3.12 x64 for this Windows user...
"%LOCALAPPDATA%\Microsoft\WindowsApps\winget.exe" install --id Python.Python.3.12 --exact --source winget --scope user --architecture x64 --silent --accept-source-agreements --accept-package-agreements --disable-interactivity
call :findpython
if defined PY goto run
echo Could not install Python automatically. Install Python 3.12 x64 from python.org and retry.
goto error
:run
"%PY%" -I -B -X utf8 "tools\launch.py" %OPT%
if not errorlevel 1 exit /b 0
:error
if not "%OPT%"=="--check" pause
exit /b 1

:findpython
set "PY="
for %%F in ("data\runtime-312\Scripts\python.exe" "%LOCALAPPDATA%\ALAS-Resource-Tray\py312\Scripts\python.exe" ".venv\Scripts\python.exe" "%LOCALAPPDATA%\Python\pythoncore-3.12-64\python.exe" "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" "%ProgramFiles%\Python312\python.exe") do (
 if not defined PY if exist "%%~fF" (
  "%%~fF" -I -B -c "import sys,struct;assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8" >nul 2>&1
  if not errorlevel 1 set "PY=%%~fF"
 )
)
if defined PY exit /b 0
for %%K in (HKCU HKLM) do for /f "tokens=2,*" %%A in ('reg.exe query "%%K\Software\Python\PythonCore\3.12\InstallPath" /v ExecutablePath 2^>nul') do if /I "%%A"=="REG_SZ" if exist "%%B" (
 "%%B" -I -B -c "import sys,struct;assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8" >nul 2>&1
 if not errorlevel 1 set "PY=%%B"
)
if defined PY exit /b 0
for /f "delims=" %%P in ('where.exe python.exe 2^>nul ^| findstr.exe /i /v "WindowsApps"') do if not defined PY (
 "%%P" -I -B -c "import sys,struct;assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8" >nul 2>&1
 if not errorlevel 1 set "PY=%%P"
)
exit /b 0
