@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Start_Basis_Remote.ps1"
if errorlevel 1 pause
