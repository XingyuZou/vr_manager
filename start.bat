@echo off
setlocal enabledelayedexpansion
title VR Manager Launcher

set "BACKEND_PORT=5000"
set "FRONTEND_PORT=5173"
set "PYTHON=%~dp0..\envs\vr_manager\Scripts\python.exe"

:menu
cls
echo ========================================
echo   VR Manager Launcher
echo ========================================
echo.
echo   1. Start Backend + Frontend
echo   2. Kill all processes
echo   3. Restart (kill then start)
echo   4. Exit
echo.
set /p choice=Enter option (1/2/3/4): 

if "%choice%"=="1" goto start_all
if "%choice%"=="2" goto kill_all
if "%choice%"=="3" goto restart
if "%choice%"=="4" goto end
goto menu

:kill_all
echo Killing processes...
rem Kill backend: any python.exe whose cmdline contains app.py
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -match 'app\.py' } | ForEach-Object { taskkill /PID $_.ProcessId /F | Out-Null }"
rem Kill frontend: any node.exe whose cmdline contains vite
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | Where-Object { $_.CommandLine -match 'vite' } | ForEach-Object { taskkill /PID $_.ProcessId /F | Out-Null }"
rem Also try port-based kill as a fallback (handles direct listeners)
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":5000 "') do if not "%%p"=="0" taskkill /PID %%p /F >nul 2>&1
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":5173 "') do if not "%%p"=="0" taskkill /PID %%p /F >nul 2>&1
echo.
echo Done. All related processes were killed.
echo.
pause
goto menu

:start_all
call :ensure_port_free "%BACKEND_PORT%"
call :ensure_port_free "%FRONTEND_PORT%"
start "VR-Manager-Backend" cmd /c "cd /d %~dp0backend && %PYTHON% app.py"
start "VR-Manager-Frontend" cmd /c "cd /d %~dp0frontend && npm run dev"
echo.
echo Backend : http://localhost:%BACKEND_PORT%
echo Frontend: http://localhost:%FRONTEND_PORT%
echo.
pause
goto menu

:restart
call :kill_all_internal
start "VR-Manager-Backend" cmd /c "cd /d %~dp0backend && %PYTHON% app.py"
start "VR-Manager-Frontend" cmd /c "cd /d %~dp0frontend && npm run dev"
echo.
echo Restarted. Backend : http://localhost:%BACKEND_PORT% / Frontend : http://localhost:%FRONTEND_PORT%
echo.
pause
goto menu

:end
exit /b

rem ===== internal kill (no pause), used by restart =====
:kill_all_internal
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -match 'app\.py' } | ForEach-Object { taskkill /PID $_.ProcessId /F | Out-Null }"
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | Where-Object { $_.CommandLine -match 'vite' } | ForEach-Object { taskkill /PID $_.ProcessId /F | Out-Null }"
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":5000 "') do if not "%%p"=="0" taskkill /PID %%p /F >nul 2>&1
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":5173 "') do if not "%%p"=="0" taskkill /PID %%p /F >nul 2>&1
exit /b

rem ===== Check if a port is already in use =====
:ensure_port_free
set "port=%~1"
set "occupied=0"
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":%~1 "') do if not "%%p"=="0" set "occupied=1"
if "%occupied%"=="1" (
    echo [WARN] Port %~1 is already in use. Please choose "Kill all processes" first.
    echo.
    pause
)
exit /b