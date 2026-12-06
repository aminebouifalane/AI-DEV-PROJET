# T22 : lance l'agent PostgreSQL (base, API, interface) avec Docker Compose, puis ouvre
# l'interface. Utilisé par le raccourci « Lancer l'agent » (lancer.bat).
#
# Nom de projet Compose fixe (ai-dev-projet) : c'est celui du dépôt d'origine. Le lanceur
# retrouve ainsi les conteneurs agent_db_* et le volume ai-dev-projet_agentdb_pgdata qui
# existent déjà sur le poste, au lieu de créer une deuxième base vide.
$ErrorActionPreference = "Stop"
$Projet = "ai-dev-projet"
$UrlUi = "http://localhost:8501"
$UrlSante = "http://127.0.0.1:8000/health"
$DelaiMaxS = 180

# Dossier d'installation : celui qui contient docker-compose.yml (ce script est dans packaging\).
$Racine = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $Racine "docker-compose.yml"))) { $Racine = $PSScriptRoot }
Set-Location $Racine

function Stop-AvecMessage([string]$Message) {
    Write-Host ""
    Write-Host $Message -ForegroundColor Red
    Write-Host ""
    Read-Host "Appuyer sur Entrée pour fermer"
    exit 1
}

Write-Host "Agent PostgreSQL : lancement" -ForegroundColor Cyan
Write-Host "Dossier : $Racine"

# 1. Docker Desktop doit tourner.
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Stop-AvecMessage "Docker n'est pas installé. Installer Docker Desktop (https://www.docker.com/products/docker-desktop/), le démarrer, puis relancer l'agent."
}
docker info --format "{{.ServerVersion}}" *> $null
if ($LASTEXITCODE -ne 0) {
    Stop-AvecMessage "Docker Desktop ne tourne pas. Le démarrer (menu Démarrer > Docker Desktop), attendre « Engine running », puis relancer l'agent."
}

# 2. .env : créé à partir de .env.example s'il manque (mots de passe de développement local).
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host ".env créé à partir de .env.example"
}

# 3. Conteneurs : réutilise les images et le volume existants ; construit les images au
#    premier lancement sur un poste neuf (plusieurs minutes).
Write-Host "docker compose up -d (projet $Projet)..."
docker compose -p $Projet up -d
if ($LASTEXITCODE -ne 0) {
    Stop-AvecMessage "Échec de « docker compose up -d ». Lire le message ci-dessus (port 5432, 8000 ou 8501 déjà pris ?)."
}

# 4. Attente de l'API (/health), avec un délai maximal.
Write-Host "Attente de l'API (au plus $DelaiMaxS s)..."
$Debut = Get-Date
$Pret = $false
while (((Get-Date) - $Debut).TotalSeconds -lt $DelaiMaxS) {
    try {
        $Reponse = Invoke-RestMethod -Uri $UrlSante -TimeoutSec 3
        if ($Reponse.status -eq "ok") { $Pret = $true; break }
    } catch { }
    Start-Sleep -Seconds 2
}
if (-not $Pret) {
    Stop-AvecMessage "L'API ne répond pas après $DelaiMaxS s. Voir « docker compose -p $Projet logs api »."
}

# 5. Interface.
Write-Host "Agent prêt : ouverture de $UrlUi" -ForegroundColor Green
Start-Process $UrlUi
Write-Host "Pour arrêter : raccourci « Arrêter l'agent » (garde les statistiques de la base)."
Start-Sleep -Seconds 4
