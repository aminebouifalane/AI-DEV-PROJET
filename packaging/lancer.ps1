# T22 : lance l'agent PostgreSQL (base, API, interface) avec Docker Compose, puis ouvre
# l'interface. Utilisé par le raccourci « Lancer l'agent » (lancer.bat, qui garde la fenêtre
# ouverte en cas d'erreur). Journal : packaging\lancer.log.
#
# Nom de projet Compose fixe (ai-dev-projet) : c'est celui du dépôt d'origine. Le lanceur
# retrouve ainsi les conteneurs agent_db_* et le volume ai-dev-projet_agentdb_pgdata qui
# existent déjà sur le poste, au lieu de créer une deuxième base vide.
$ErrorActionPreference = "Continue"
$Projet = "ai-dev-projet"
$UrlUi = "http://localhost:8501"
$UrlSante = "http://127.0.0.1:8000/health"
$DelaiNormalS = 180
$DelaiPremierS = 900   # premier lancement : construction des images (15 min au plus)
$Journal = Join-Path $PSScriptRoot "lancer.log"

# Dossier d'installation : celui qui contient docker-compose.yml (ce script est dans packaging\).
$Racine = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $Racine "docker-compose.yml"))) { $Racine = $PSScriptRoot }
Set-Location $Racine

function Write-Journal([string]$Texte) {
    Add-Content -Path $Journal -Value ("{0:yyyy-MM-dd HH:mm:ss}  {1}" -f (Get-Date), $Texte) -Encoding UTF8
}

function Write-Etape([string]$Texte, [string]$Couleur = "Gray") {
    Write-Host $Texte -ForegroundColor $Couleur
    Write-Journal $Texte
}

# Arrêt sur erreur : cause, quoi faire, puis code 1 (lancer.bat met la fenêtre en pause).
function Stop-AvecErreur([string]$Cause, [string]$Action) {
    Write-Host ""
    Write-Host "ERREUR : $Cause" -ForegroundColor Red
    Write-Host "Que faire : $Action" -ForegroundColor Yellow
    Write-Host "Détails dans le journal : $Journal"
    Write-Journal "ERREUR : $Cause | Que faire : $Action"
    exit 1
}

# Exécute docker en recopiant sa sortie à l'écran et dans le journal ; renvoie le code de sortie.
function Invoke-Docker([string[]]$Arguments) {
    Write-Journal ("docker " + ($Arguments -join " "))
    & docker @Arguments 2>&1 | ForEach-Object {
        $l = "$_"
        Write-Host "  $l"
        Add-Content -Path $Journal -Value "    $l" -Encoding UTF8
    }
    return $LASTEXITCODE
}

function Test-ConteneurActif([string]$Nom) {
    return [bool](docker ps -q --filter "name=^$Nom$" 2>$null)
}

Write-Journal "----- lancement -----"
Write-Etape "Agent PostgreSQL : lancement" Cyan
Write-Etape "Dossier : $Racine"

# 1. Docker installé, puis Docker Desktop démarré.
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Stop-AvecErreur "Docker n'est pas installé sur ce PC (commande « docker » introuvable)." `
        "installer Docker Desktop (https://www.docker.com/products/docker-desktop/), le démarrer, puis relancer l'agent."
}
docker info --format "{{.ServerVersion}}" *> $null
if ($LASTEXITCODE -ne 0) {
    Stop-AvecErreur "Docker Desktop n'est pas démarré (le moteur Docker ne répond pas)." `
        "ouvrir Docker Desktop (menu Démarrer), attendre « Engine running » en bas à gauche, puis relancer l'agent."
}

# 2. Ports 8000 (API) et 8501 (interface) : pris par un autre programme que nos conteneurs ?
foreach ($p in @(@{Port = 8000; Nom = "API"; Conteneur = "agent_db_api"},
                 @{Port = 8501; Nom = "interface"; Conteneur = "agent_db_ui"})) {
    if (Test-ConteneurActif $p.Conteneur) { continue }
    $c = Get-NetTCPConnection -LocalPort $p.Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) {
        $proc = (Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue).ProcessName
        Stop-AvecErreur "le port $($p.Port) ($($p.Nom)) est déjà pris par un autre programme ($proc, PID $($c.OwningProcess))." `
            "fermer ce programme (par exemple une API ou un Streamlit lancé à la main dans un terminal), puis relancer l'agent."
    }
}

# 3. .env : créé à partir de .env.example s'il manque (mots de passe de développement local).
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Etape ".env créé à partir de .env.example"
}

# 4. Premier lancement : images absentes, Docker Compose les construit (plusieurs minutes).
$Delai = $DelaiNormalS
$Images = docker compose -p $Projet config --images 2>$null
$Manquantes = @($Images | Where-Object { $_ -and -not (docker image ls -q $_ 2>$null) })
if ($Manquantes.Count -gt 0) {
    $Delai = $DelaiPremierS
    Write-Etape "Premier lancement : construction des images Docker (5 à 10 min)…" Yellow
    Write-Etape "Images à construire : $($Manquantes -join ', ')"
}

# 5. Conteneurs : réutilise les images et le volume existants.
Write-Etape "docker compose up -d (projet $Projet)..."
if ((Invoke-Docker @("compose", "-p", $Projet, "up", "-d")) -ne 0) {
    Stop-AvecErreur "« docker compose up -d » a échoué (voir les lignes ci-dessus)." `
        "vérifier que les ports 5432, 8000 et 8501 sont libres et la connexion Internet (premier lancement), puis relancer l'agent."
}

# 6. Attente de l'API (/health), avec un délai maximal ; arrêt immédiat si le conteneur s'arrête.
Write-Etape "Attente de l'API (au plus $([int]($Delai / 60)) min)..."
$Debut = Get-Date
$Pret = $false
while (((Get-Date) - $Debut).TotalSeconds -lt $Delai) {
    try {
        if ((Invoke-RestMethod -Uri $UrlSante -TimeoutSec 3).status -eq "ok") { $Pret = $true; break }
    } catch { }
    if (-not (Test-ConteneurActif "agent_db_api") -and ((Get-Date) - $Debut).TotalSeconds -gt 20) { break }
    Start-Sleep -Seconds 2
}
if (-not $Pret) {
    Write-Journal "Dernières lignes du journal de l'API :"
    docker logs --tail 30 agent_db_api 2>&1 | ForEach-Object { Add-Content -Path $Journal -Value "    $_" -Encoding UTF8 }
    Stop-AvecErreur "l'API ne répond pas sur $UrlSante après $([int]((Get-Date) - $Debut).TotalSeconds) s." `
        "lire la fin du journal (erreurs de l'API recopiées). Causes fréquentes : mot de passe de .env différent de celui de la base existante, mémoire de Docker Desktop insuffisante. Puis relancer l'agent."
}

# 7. Interface.
Write-Etape "Agent prêt : ouverture de $UrlUi" Green
Start-Process $UrlUi
Write-Host "Pour arrêter : raccourci « Arrêter l'agent » (garde les statistiques de la base)."
Start-Sleep -Seconds 4
exit 0
