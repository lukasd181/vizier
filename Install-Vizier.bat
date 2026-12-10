@echo off
rem Double-click to install or update Vizier on Windows. See SETUP.md.
title Vizier installer
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-windows.ps1" %*
echo.
pause
