@echo off
rem T22 : double-clic pour arreter l agent proprement ; en cas d erreur, la fenetre reste ouverte.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0arreter.ps1"
if errorlevel 1 (
  echo.
  echo Appuyez sur une touche pour fermer
  pause >nul
  exit /b 1
)
