# Remise de la semaine 1 : projet n° 11, agent de gestion de base de données

Binôme : Amine Bouifalane (`@aminebouifalane`) et Wissal Faquih (`@wissalfaquih-dotcom`, coordinatrice).
Dépôt : `aminebouifalane/AI-DEV-PROJET` · Étiquette de remise : `semaine1-remis`

Le projet n'utilise **aucun modèle de langage** : l'agent repose sur trois modèles que nous entraînons nous-mêmes (M1, M2, M3) sur des données que nous générons. Le [dossier de lancement](../dossier-lancement.md) (version 2) décrit le cadrage initial ; **les quatre livrables ci-dessous font foi**.

## Livrables

| Livrable | Fichier | Rédacteur | Relecteur | Pull request(s) |
| :-- | :-- | :-- | :-- | :-- |
| 1. Descriptif du projet | [`1-descriptif.md`](1-descriptif.md) | Amine Bouifalane | Wissal Faquih | #9 |
| 2. Dataset | [`2-dataset.md`](2-dataset.md) + [`data/sample/`](../../data/sample/) | Wissal Faquih | Amine Bouifalane | #32 (échantillon : #30, #31) |
| 3. Maquette globale | [`3-maquette.md`](3-maquette.md) + [`img/`](img/) | Amine Bouifalane | Wissal Faquih | #19, correction #33 |
| 4. Pipeline des tâches | [`4-pipeline.md`](4-pipeline.md) | Wissal Faquih (consolidation) | Amine Bouifalane | #38 |

Chaque livrable a un rédacteur et un relecteur distincts. Trois pull requests de la semaine 1 avaient été fusionnées sans approbation formelle : #8 (T1), #9 (L1) et #19 (L3). Les relectures ont été rattrapées le 2 décembre : L3 dans la PR #33 (critères vérifiés et approuvés), L1 et T1 par un avis de relecture sur #9 et #8, et les critères d'acceptation de L1 cochés par la relectrice. Depuis, chaque pull request est approuvée par son relecteur avant fusion.

## Jalon de la semaine 1 : dossier, base chargée, prototype

| Tâche | Responsable | Résultat | PR |
| :-- | :-- | :-- | :-- |
| T1 : PostgreSQL 16 + HypoPG, rôle `readonly_user` | Amine | Base Docker, agent en lecture seule garantie par les droits (13 tests) | #8 |
| T2 : TPC-H SF 0,1 et SF 1 | Wissal | 866 602 et 8 661 245 lignes, génération reproductible (SHA-256), vrai `data/sample/` | #30, #35 |
| T3 : charge de travail | Wissal | 22 requêtes + `orders_skew`, export réel de `pg_stat_statements`, `queries.jsonl`, 3 plans | #31 |
| T4 : prototype | Amine | `python prototype.py` : top 5, plans, caractéristiques `est_*` / `act_*`, diagnostic par règles | #34 |

## Reproduire en local

```bash
cp .env.example .env
python -m venv .venv
source .venv/Scripts/activate   # Git Bash sous Windows
pip install -r requirements.txt
docker compose up -d --build db
bash scripts/generate_tpch.sh
python scripts/load_tpch.py
python scripts/run_workload.py
python prototype.py
REQUIRE_DB=1 REQUIRE_TPCH=1 python -m pytest -q
```

Avant d'éteindre le poste : `docker compose stop` (un arrêt brutal efface les statistiques de `pg_stat_statements` ; voir le livrable 4, section 4.4).

## Checklist de remise

- [x] `docs/semaine1/README.md` avec la répartition rédacteurs et relecteurs
- [x] Les quatre livrables fusionnés sur `main`, chacun par une pull request approuvée par son relecteur
- [x] Échantillon de données dans `data/sample/`
- [x] Schéma et écrans visibles sur GitHub
- [x] Issues GitHub créées pour les tâches du pipeline (18 issues, T1 à T18)
- [ ] Étiquette `semaine1-remis` posée et enseignant prévenu
