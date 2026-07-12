@echo off
REM Trade-copier daemon. MUST run in the interactive desktop session
REM (MT5 terminals cannot run as a service). Start from the repo root.
cd /d "%~dp0"
if "%COPIER_PYTHON%"=="" set COPIER_PYTHON=python
"%COPIER_PYTHON%" -m backend.copier
pause
