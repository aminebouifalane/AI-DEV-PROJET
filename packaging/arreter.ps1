# T22 : arrête l'agent PostgreSQL proprement (docker compose stop). Utilisé par le raccourci
# « Arrêter l'agent » (arreter.bat). Même nom de projet Compose que lancer.ps1.
$ErrorActionPreference = "Stop"
$Projet = "ai-dev-projet"

$Racine = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $Racine "docker-compose.yml"))) { $Racine = $PSScriptRoot }
Set-Location $Racine

Write-Host "Agent PostgreSQL : arrêt" -ForegroundColor Cyan
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "Docker n'est pas installé : rien à arrêter." -ForegroundColor Yellow
    Start-Sleep -Seconds 4
    exit 0
}
docker compose -p $Projet stop
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERREUR : « docker compose stop » a échoué (Docker Desktop n'est sans doute pas démarré)." -ForegroundColor Red
    Write-Host "Que faire : ouvrir Docker Desktop, attendre « Engine running », puis relancer « Arrêter l'agent »." -ForegroundColor Yellow
    exit 1
}
Write-Host ""
Write-Host "Agent arrêté. Toujours arrêter ainsi avant d'éteindre le PC : un arrêt brutal efface" -ForegroundColor Green
Write-Host "les statistiques de pg_stat_statements (écran « Requêtes lentes » vide)." -ForegroundColor Green
Start-Sleep -Seconds 5
