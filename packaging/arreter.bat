@echo off
rem T22 : double-clic pour arreter l agent proprement (docker compose stop).
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0arreter.ps1"
