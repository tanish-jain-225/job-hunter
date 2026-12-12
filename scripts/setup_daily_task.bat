@echo off
:: Setup Windows Task Scheduler for Daily Job Hunter Digest
:: Runs python auto.py every day at 5:00 AM

set TASK_NAME=JobHunterDailyDigest
for %%I in ("%~dp0..") do set SCRIPT_DIR=%%~fI
set SCRIPT_PATH=%SCRIPT_DIR%\auto.py

echo =========================================================
echo  Setting up Windows Scheduled Task: %TASK_NAME%
echo  Target: %SCRIPT_PATH%
echo  Schedule: Daily at 5:00 AM
echo =========================================================

schtasks /create /tn "%TASK_NAME%" /tr "python \"%SCRIPT_PATH%\"" /sc daily /st 05:00 /f

if %ERRORLEVEL% EQU 0 (
    echo.
    echo SUCCESS: Task '%TASK_NAME%' created successfully!
    echo It will run automatically every day at 05:00 AM.
) else (
    echo.
    echo ERROR: Failed to create scheduled task. Try running this script as Administrator.
)
pause
