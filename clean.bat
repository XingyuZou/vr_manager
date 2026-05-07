@echo off
chcp 65001 >nul
echo ========================================
echo   VR Manager - 清理生成文件
echo ========================================
echo.
echo 将删除以下内容:
echo   - 数据库文件 (backend\vr_manager.db*)
echo   - 预览图目录 (previews\)
echo.
set /p confirm="确认删除? (y/N): "
if /i not "%confirm%"=="y" (
    echo 已取消
    pause
    exit /b
)

echo.
echo [1/2] 删除数据库...
del /q "%~dp0backend\vr_manager.db" 2>nul
del /q "%~dp0backend\vr_manager.db-shm" 2>nul
del /q "%~dp0backend\vr_manager.db-wal" 2>nul
echo   数据库已删除

echo [2/2] 删除预览图...
if exist "%~dp0previews" (
    rmdir /s /q "%~dp0previews"
    echo   预览图已删除
) else (
    echo   预览图目录不存在，跳过
)

echo.
echo 清理完成。
pause
