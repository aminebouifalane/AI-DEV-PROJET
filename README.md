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

## Prérequis

- Docker Desktop (ou Docker Engine) avec Docker Compose
- Python 3.11 ou plus récent
- Git

## Démarrer la base

```bash
git clone https://github.com/aminebouifalane/AI-DEV-PROJET.git
cd AI-DEV-PROJET
cp .env.example .env
docker compose up -d --build db
docker compose ps          # attendre l'état (healthy)
```

La base `tpch` (facteur d'échelle 1) et la base `tpch_sf01` (facteur 0,1) sont créées avec les extensions `pg_stat_statements` et `hypopg`, ainsi que le rôle `readonly_user` utilisé par l'agent.

## Lancer les tests

```bash
python -m venv .venv
source .venv/bin/activate      # Windows (Git Bash) : source .venv/Scripts/activate
pip install -r requirements.txt
python -m pytest -v
ruff check . && ruff format --check .
```

Les tests marqués `db` exigent la base démarrée ; sans elle, ils sont ignorés.

## Structure du dépôt

| Dossier | Contenu |
| :--- | :--- |
| `db/` | Image PostgreSQL 16 + HypoPG et script d'initialisation |
| `src/api/` | API FastAPI |
| `tests/` | Tests pytest (`tests/db/` : vérification de la base) |
| `data/sample/` | Échantillon des données |
| `docs/` | Dossier de lancement et documentation |

## Avancement

| Semaine | Jalon |
| :--- | :--- |
| 1 | Dossier de lancement, base chargée, prototype en script |
| 2 | Données d'entraînement générées, modèles M1 et M2 entraînés |
| 3 | MVP (F1, F2) avec API, interface, Docker et CI |
| 4 | F3, résultats mesurés, gel du code (`v1.0`), soutenance |

## Données

La base analysée est **dérivée de TPC-H** (outil `dbgen` du Transaction Processing Performance Council). Nos mesures ne sont pas des « résultats TPC-H » au sens du TPC.
