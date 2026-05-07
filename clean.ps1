Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  VR Manager - Clean Generated Files" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "Will delete:" -ForegroundColor Yellow
Write-Host "  - Database (backend\vr_manager.db*)"
Write-Host "  - Previews  (previews\)"
Write-Host ""

$confirm = Read-Host "Confirm? (y/N)"
if ($confirm -ne "y") {
    Write-Host "Cancelled."
    Read-Host "Press Enter to exit"
    exit
}

Write-Host ""
Write-Host "[1/2] Removing database..." -ForegroundColor Gray
Remove-Item "$PSScriptRoot\backend\vr_manager.db" -Force -ErrorAction SilentlyContinue
Remove-Item "$PSScriptRoot\backend\vr_manager.db-shm" -Force -ErrorAction SilentlyContinue
Remove-Item "$PSScriptRoot\backend\vr_manager.db-wal" -Force -ErrorAction SilentlyContinue
Write-Host "       Database removed" -ForegroundColor Green

Write-Host "[2/2] Removing previews..." -ForegroundColor Gray
if (Test-Path "$PSScriptRoot\previews") {
    Remove-Item "$PSScriptRoot\previews" -Recurse -Force
    Write-Host "       Previews removed" -ForegroundColor Green
} else {
    Write-Host "       No previews directory, skipped" -ForegroundColor Gray
}

Write-Host ""
Write-Host "Done." -ForegroundColor Green
Read-Host "Press Enter to exit"
