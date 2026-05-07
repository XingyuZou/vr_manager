@echo off
chcp 65001 >nul
echo ========================================
echo   VR Manager - 一键启动
echo ========================================
echo.
echo [1/2] 启动后端 (Flask :5000)...
start "VR-Manager-Backend" cmd /c "cd /d %~dp0backend && D:\trae_code\envs\vr_manager\Scripts\python.exe app.py"

echo [2/2] 启动前端 (Vite dev server)...
start "VR-Manager-Frontend" cmd /c "cd /d %~dp0frontend && npm run dev"

echo.
echo 后端: http://localhost:5000
echo 前端: http://localhost:5173  (Vite 默认端口)
echo.
echo 按任意键关闭此窗口...
pause >nul
