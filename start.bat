@echo off
echo ========================================
echo   VR Manager
echo ========================================
echo.
echo Backend :5000 / Frontend Vite
echo.

start "VR-Manager-Backend" cmd /c "cd /d %~dp0backend && D:\trae_code\envs\vr_manager\Scripts\python.exe app.py"
start "VR-Manager-Frontend" cmd /c "cd /d %~dp0frontend && npm run dev"

echo Backend : http://localhost:5000
echo Frontend: http://localhost:5173
echo.
pause
