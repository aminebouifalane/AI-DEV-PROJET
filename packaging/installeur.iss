; T22 : installeur Windows de l'agent PostgreSQL (Inno Setup 7).
; Compilation : "C:\Program Files\Inno Setup 7\ISCC.exe" packaging\installeur.iss
; Résultat : dist\AgentPostgreSQL-Setup-1.0.0.exe (non versionné).
;
; L'installeur copie seulement ce qu'il faut pour « docker compose up » : code, modèles,
; Dockerfiles, compose, init SQL, .streamlit, .env.example. Jamais .env, .git, .venv ni les
; gros fichiers de données (data/raw, data/d1, data/d2). Les conteneurs et le volume de la
; base sont gérés par Docker : la désinstallation n'y touche pas.

#define NomApp "Agent PostgreSQL"
#define VersionApp "1.0.0"

[Setup]
AppId={{7C2E4B1A-5D3F-4E8B-9A61-2F0D8C4B7E15}
AppName={#NomApp}
AppVersion={#VersionApp}
AppVerName={#NomApp} {#VersionApp}
AppPublisher=Amine Bouifalane et Wissal Faquih
DefaultDirName={autopf}\AgentPostgreSQL
DefaultGroupName={#NomApp}
DisableProgramGroupPage=yes
; Installation dans le dossier de l'utilisateur, sans droits administrateur.
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=AgentPostgreSQL-Setup-{#VersionApp}
SetupIconFile=agent.ico
UninstallDisplayIcon={app}\packaging\agent.ico
UninstallDisplayName={#NomApp}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "bureau"; Description: "Créer les raccourcis « Lancer l'agent » et « Arrêter l'agent » sur le Bureau"

[Files]
Source: "..\docker-compose.yml"; DestDir: "{app}"
Source: "..\.dockerignore"; DestDir: "{app}"
Source: "..\.env.example"; DestDir: "{app}"
Source: "..\requirements.txt"; DestDir: "{app}"
Source: "..\README.md"; DestDir: "{app}"
Source: "..\.streamlit\config.toml"; DestDir: "{app}\.streamlit"
Source: "..\db\*"; DestDir: "{app}\db"; Flags: recursesubdirs
Source: "..\docker\*"; DestDir: "{app}\docker"; Flags: recursesubdirs
Source: "..\src\*"; DestDir: "{app}\src"; Excludes: "__pycache__,*.pyc"; Flags: recursesubdirs
Source: "..\scripts\*"; DestDir: "{app}\scripts"; Excludes: "__pycache__,*.pyc"; Flags: recursesubdirs
Source: "..\models\*.joblib"; DestDir: "{app}\models"
Source: "..\results\*"; DestDir: "{app}\results"; Flags: recursesubdirs
Source: "..\data\workload\*"; DestDir: "{app}\data\workload"; Flags: recursesubdirs
Source: "lancer.ps1"; DestDir: "{app}\packaging"
Source: "arreter.ps1"; DestDir: "{app}\packaging"
Source: "lancer.bat"; DestDir: "{app}\packaging"
Source: "arreter.bat"; DestDir: "{app}\packaging"
Source: "agent.ico"; DestDir: "{app}\packaging"

[Icons]
Name: "{group}\Lancer l'agent"; Filename: "{app}\packaging\lancer.bat"; WorkingDir: "{app}"; IconFilename: "{app}\packaging\agent.ico"
Name: "{group}\Arrêter l'agent"; Filename: "{app}\packaging\arreter.bat"; WorkingDir: "{app}"; IconFilename: "{app}\packaging\agent.ico"
Name: "{group}\Désinstaller {#NomApp}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Lancer l'agent"; Filename: "{app}\packaging\lancer.bat"; WorkingDir: "{app}"; IconFilename: "{app}\packaging\agent.ico"; Tasks: bureau
Name: "{autodesktop}\Arrêter l'agent"; Filename: "{app}\packaging\arreter.bat"; WorkingDir: "{app}"; IconFilename: "{app}\packaging\agent.ico"; Tasks: bureau

[Run]
Filename: "{app}\packaging\lancer.bat"; WorkingDir: "{app}"; Description: "Lancer l'agent maintenant"; Flags: postinstall nowait skipifsilent shellexec

[UninstallDelete]
; .env est créé par le lanceur (copie de .env.example) : il ne vient pas de l'installeur.
Type: files; Name: "{app}\.env"
; Journal du lanceur (packaging\lancer.log), écrit après l'installation.
Type: files; Name: "{app}\packaging\lancer.log"

[Code]
function DockerInstalle(): Boolean;
begin
  Result := FileExists(ExpandConstant('{commonpf64}\Docker\Docker\Docker Desktop.exe'))
    or FileExists(ExpandConstant('{localappdata}\Programs\Docker\Docker\Docker Desktop.exe'))
    or RegKeyExists(HKLM, 'SOFTWARE\Docker Inc.\Docker Desktop');
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  if not DockerInstalle() then
    Result := SuppressibleMsgBox(
      'Docker Desktop ne semble pas installé sur ce PC.' + #13#10 + #13#10 +
      'L''agent a besoin de Docker Desktop pour démarrer la base, l''API et l''interface.' + #13#10 +
      'Installer Docker Desktop (https://www.docker.com/products/docker-desktop/) avant de lancer l''agent.' + #13#10 + #13#10 +
      'Continuer l''installation quand même ?',
      mbConfirmation, MB_YESNO, IDYES) = IDYES;
end;
