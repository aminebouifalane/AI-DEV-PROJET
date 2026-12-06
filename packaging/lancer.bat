@echo off
rem T22 : double-clic pour lancer l agent ; en cas d erreur, la fenetre reste ouverte.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0lancer.ps1"
if errorlevel 1 (
  echo.
  echo Appuyez sur une touche pour fermer
  pause >nul
  exit /b 1
)
