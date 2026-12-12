# Agent de gestion de base de données (projet n° 11)

Projet de cours IA-DEV · binôme :

| Membre | Compte GitHub |
| :--- | :--- |
| Amine Bouifalane | `@aminebouifalane` |
| Wissal Faquih | `@wissalfaquih-dotcom` |

## Sujet

Un agent qui aide les développeurs et les DBA à optimiser une base PostgreSQL. Il **propose, mais ne modifie jamais la base** :

- **F1** : il détecte les 10 requêtes les plus coûteuses (`pg_stat_statements`), analyse leur plan `EXPLAIN` et le modèle **M1** classe la cause de lenteur parmi 6 classes, avec une explication en français ;
- **F2** : il liste les index candidats, le modèle **M2** prédit le gain de chacun, et HypoPG vérifie les meilleurs sans rien créer ; un index n'est proposé que si le gain vérifié dépasse 20 % ;
- **F3** : le modèle **M3** estime le temps d'exécution d'une requête à partir de son plan, sans l'exécuter.

Les trois modèles sont entraînés par nous (scikit-learn, LightGBM) sur des données générées à partir d'une base dérivée de TPC-H. Aucun modèle de langage n'est utilisé.

Détails : [descriptif du projet](docs/semaine1/1-descriptif.md) · [équipe](docs/equipe.md).

## Résultats

Rapport final : [`docs/rapport.pdf`](docs/rapport.pdf) · présentation : [`docs/presentation.pdf`](docs/presentation.pdf) · fiches des modèles : [`docs/models/`](docs/models/) ·
indicateurs : [`results/metrics.json`](results/metrics.json).

| Objectif de L1 (1.9) | Mesuré | Atteint |
| :--- | :--- | :-: |
| M1 : F1 macro ≥ 0,85 et supérieur aux règles | 0,933 (règles : 0,706) | ✅ |
| M2 : top-1 ≥ 0,70 ; Spearman ≥ 0,7 | 0,388 ; 0,590 | ❌ |
| M3 : R² ≥ 0,7 ; erreur relative médiane ≤ 50 % | 0,793 ; 28,7 % | ✅ |
| Agent : cause correcte ≥ 9 sur 12 cas lents | 7 sur 12 | ❌ |
| Agent : gain de temps réel médian ≥ 50 % | 91,8 % (sur 4 cas) | ✅ |
| Agent : modifications de structure = 0 | 0 | ✅ |

## Prérequis

- Docker Desktop (ou Docker Engine) avec Docker Compose
- Python 3.12 et Bash (Git Bash sous Windows), pour préparer les données et lancer les tests
- Git

## Installation en 3 commandes

```bash
git clone https://github.com/aminebouifalane/AI-DEV-PROJET.git && cd AI-DEV-PROJET
cp .env.example .env
docker compose up -d --build      # base, API et interface ; attendre que db soit (healthy)
```

- API : <http://127.0.0.1:8000/docs> · interface : <http://127.0.0.1:8501> (ports publiés sur `127.0.0.1` seulement).
- L'API et l'interface se connectent avec `readonly_user` uniquement ; l'API refuse de démarrer avec un autre rôle.
- Mémoire : avec moins de 4 Go pour la VM Docker, `/recommend` est lent dans le conteneur (97,7 s sur Q18, contre 15,3 s
  avec l'API lancée hors Docker, PR #56). Pour la démo, on peut lancer l'API hors Docker (voir plus bas).

## Installation Windows (installeur)

- **Prérequis** : Docker Desktop installé et démarré (« Engine running »). Aucun droit administrateur nécessaire.
- **Installer** : double-clic sur `AgentPostgreSQL-Setup-1.0.0.exe` (construit par
  `"C:\Program Files\Inno Setup 7\ISCC.exe" packaging\installeur.iss`, sortie dans `dist/`, non versionnée).
- **Utiliser** : raccourci « Lancer l'agent » (menu Démarrer ou Bureau). Il démarre la base, l'API et l'interface
  avec Docker Compose, attend l'API puis ouvre <http://localhost:8501>. « Arrêter l'agent » fait `docker compose stop`.
- Le lanceur utilise toujours le projet Compose `ai-dev-projet` : il retrouve les conteneurs et le volume de données
  déjà présents sur le poste. La désinstallation ne supprime ni les conteneurs ni le volume.
- **Limite** : sur un autre PC, le premier lancement construit les images (plusieurs minutes, connexion Internet
  requise) et **la base est vide** : l'écran « Requêtes lentes » reste vide tant que les données n'ont pas été générées
  depuis un clone du dépôt (section suivante : `bash scripts/generate_tpch.sh`, `python scripts/load_tpch.py`,
  `python scripts/run_workload.py`, environ 20 min pour la dernière).

## Préparer les données (une fois)

La base démarre avec les extensions et les rôles, mais **sans données TPC-H** (non versionnées). Il faut les générer,
les charger, puis remplir `pg_stat_statements` :

```bash
python -m venv .venv
source .venv/Scripts/activate     # Git Bash sous Windows ; Linux / macOS : source .venv/bin/activate
pip install -r requirements.txt
bash scripts/generate_tpch.sh     # dbgen 2.14.0 dans Docker, SF 0,1 et SF 1, empreintes SHA-256 contrôlées
python scripts/load_tpch.py       # chargement des deux bases
python scripts/run_workload.py    # charge de référence (environ 20 min), remplit pg_stat_statements
```

- Ne relancez pas `load_tpch.py` sans raison : il change les OID, donc tous les `queryid`, et oblige à relancer
  `run_workload.py`.
- Les modèles (`models/*.joblib`) sont versionnés : aucun entraînement n'est nécessaire pour utiliser l'agent.
- Pour régénérer D1, D2 et les modèles : `scripts/generate_d1.py`, `generate_d2.py`, `build_features.py`,
  `build_d2_features.py`, `train_m1.py`, `train_m2.py`, `train_m3.py` (durées dans les PR #46 à #52).

## Arrêter la base

```bash
docker compose stop
```

**Toujours arrêter ainsi avant d'éteindre le poste** : un arrêt brutal du conteneur efface les statistiques de
`pg_stat_statements`, et il faut alors relancer `python scripts/run_workload.py` (livrable 4, section 4.4).

## Utilisation hors Docker (développement, démo)

```bash
docker compose up -d db
.venv/Scripts/uvicorn src.api.main:app          # terminal 1 ; Linux / macOS : .venv/bin/uvicorn
.venv/Scripts/streamlit run src/ui/app.py       # terminal 2
.venv/Scripts/python scripts/run_agent.py q18 --db tpch   # agent seul, avec contrôles avant / après
.venv/Scripts/python eval.py                    # jeu de test de 24 cas (environ 3 à 4 min)
```

Dans `.env`, gardez `127.0.0.1` et non `localhost` dans `DB_URL` : sous Windows, `localhost` fait perdre environ 2 s
par connexion (PR #54).

## Démonstration et diaporama

- Scénario minuté et plans B : [`docs/demo.md`](docs/demo.md). Avant la démo :
  `.venv/Scripts/python scripts/check_demo.py` (base healthy, autres conteneurs arrêtés, `.env` en `127.0.0.1`, ports
  8000 et 8501 libres, seules les clés primaires, Q18 dans E1). Le script n'arrête et ne modifie rien.
- Diaporama : [`docs/diaporama.md`](docs/diaporama.md), au format [Marp](https://marp.app/). Export en PDF (Node.js
  requis) :

```bash
npx @marp-team/marp-cli docs/diaporama.md --pdf
```

- Rapport : le rapport final est [`docs/rapport.pdf`](docs/rapport.pdf) ; l'ancienne version source est archivée dans [`docs/archive/rapport_v1.md`](docs/archive/rapport_v1.md).

## Lancer les tests

```bash
ruff check . && ruff format --check .
REQUIRE_DB=1 REQUIRE_TPCH=1 python -m pytest -q
```

Sans base, les tests qui en ont besoin sont ignorés ; `REQUIRE_DB=1` les rend obligatoires. La CI (GitHub Actions)
tourne contre l'image de la base, mais sans TPC-H : les tests de l'agent, de l'API et de l'interface sur données
réelles ne tournent qu'en local.

## Structure du dépôt

| Dossier | Contenu |
| :--- | :--- |
| `db/` | Image PostgreSQL 16 + HypoPG, `init.sql` (rôle `readonly_user`) |
| `docker/` | Dockerfiles de l'API et de l'interface |
| `src/` | Caractéristiques (`features.py`), candidats, règles, agent LangGraph (`agent/`), API (`api/`), interface (`ui/`), M3 |
| `scripts/` | Génération TPC-H, charge, D1, D2, entraînements, gains réels |
| `models/` | M1, M1-est, M2, M3 (`.joblib`) |
| `results/` | Métriques et résultats versionnés |
| `tests/` | Tests pytest (`db/`, `api/`, `ui/`, `eval/cases.yaml`) |
| `data/` | Échantillons versionnés (`sample/`) et charge (`workload/`) ; D1 et D2 non versionnés |
| `docs/` | Livrables de la semaine 1, rapport, fiches des modèles, décisions de T9, T10, T16 |

## Avancement

| Semaine | Jalon | État |
| :--- | :--- | :--- |
| 1 | Dossier de lancement, base chargée, prototype en script | Remise (étiquette `semaine1-remis`) |
| 2 à 4 | D1, D2, M1, M1-est, M2, M3, agent, API, interface, Docker, CI, évaluation | Réalisées du 2 au 4 décembre 2026 (T5 à T16, PR #46 à #58) |
| – | Démonstration (T17), puis gel du code | Scénario et diaporama prêts (`docs/demo.md`, `docs/diaporama.md`) ; étiquette `v1.0` posée après T17 |

## Données

La base analysée est **dérivée de TPC-H** (outil `dbgen` du Transaction Processing Performance Council). Nos mesures ne sont pas des « résultats TPC-H » au sens du TPC.
