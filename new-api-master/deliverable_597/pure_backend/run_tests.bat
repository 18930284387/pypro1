@echo off
setlocal
set SCRIPT_DIR=%~dp0
cd /d "%SCRIPT_DIR%"
set PYTHONPATH=%SCRIPT_DIR%
set PYTHONDONTWRITEBYTECODE=1
if not exist "test-reports" mkdir "test-reports"

echo [tests] integration
python -m pytest -m "not e2e" --junitxml "test-reports/integration.xml"
if errorlevel 1 exit /b %errorlevel%

echo [tests] e2e
python -m pytest -m e2e --junitxml "test-reports/e2e.xml"
if errorlevel 1 exit /b %errorlevel%

endlocal
