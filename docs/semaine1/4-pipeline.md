# Livrable 4 : pipeline des tâches prévues

**Projet n° 11 : Agent de gestion de base de données**
Consolidatrice : Wissal Faquih (`@wissalfaquih-dotcom`) · Relecteur : Amine Bouifalane (`@aminebouifalane`)
Version 2 · 2 décembre 2026 · Références : [livrable 1](1-descriptif.md), [livrable 2](2-dataset.md), [livrable 3](3-maquette.md)

> Chaque tâche est une issue GitHub du dépôt (étiquettes `F1`, `F2`, `F3`, `données`, `modèle`, `infra`, `documentation`, `semaine-N`), fermée par la pull request qui la réalise. Chaque membre a saisi ses propres tâches : Wissal les lignes T2, T3, T5, T8, T11, T13, T14, T15, T18 ; Amine les lignes T1, T4, T6, T7, T9, T10, T12, T16, T17.
>
> Par rapport au dossier de lancement, ce pipeline intègre les décisions du livrable 1 (M1-est, lecture seule, `queries.jsonl`) et ce que la semaine 1 a appris (voir 4.4).

---

## 4.1 Liste des tâches

| ID | Tâche | Fonct. | Responsable | Dépend de | Sem. | Durée | Terminée quand ? (critère vérifiable) | Issue | État au 2 déc. |
| :-- | :-- | :-- | :-- | :-- | :-: | :-: | :-- | :-: | :-- |
| T1 | Image PostgreSQL 16 + HypoPG, `init.sql`, rôle `readonly_user`, compose sans Ollama | Infra | Amine | – | 1 | 1 j | `docker compose up db` démarre ; `CREATE EXTENSION hypopg` et `pg_stat_statements` fonctionnent ; `readonly_user` ne peut ni écrire ni créer (13 tests `tests/db/test_t1_db.py`). | #7 | ✅ PR #8 |
| T2 | Générer TPC-H SF 0,1 et SF 1 avec `dbgen`, charger les deux bases, produire le vrai `data/sample/` | F1, F2, F3 | Wissal | T1 | 1 | 1 j | `lineitem` = 600 572 et 6 001 215 lignes ; génération reproductible (empreintes SHA-256) ; clés primaires seules ; `pytest tests/db/test_t2_tpch.py` vert. | #20 | ✅ PR #30 |
| T3 | Script de charge (22 requêtes + `orders_skew`), export réel de `pg_stat_statements`, `queries.jsonl`, 3 plans | F1 | Wissal | T2 | 1 | 1 j | `scripts/run_workload.py` remplit `pg_stat_statements` ; `queries.jsonl` a un `queryid` vérifié par requête ; 3 plans dans `data/sample/plans/`. | #22 | ✅ PR #31 |
| T4 | Prototype : top 5, `EXPLAIN` JSON, premières caractéristiques, diagnostic par règles (référence pour M1) | F1 | Amine | T2, T3 | 1 | 1 j | `python prototype.py` affiche, pour 3 requêtes, les caractéristiques extraites et une cause trouvée par règles. | #11 | ✅ PR #34 |
| T5 | Générateur D1 : 30 gabarits × défauts introduits, exécution et sauvegarde des plans | F1, F3 | Wissal | T3 | 2 | 2 j | ≥ 3 000 plans JSON avec étiquette et temps, environ 500 par classe, dans `data/d1/` (`plans_meta.csv`). | #25 | À faire |
| T6 | `features.py` : part des 19 caractéristiques de `src/features.py` issues de T4 (11 `est_*`, 8 `act_*`) et les porte à environ 25, tests unitaires | F1, F2, F3 | Amine | T4 | 2 | 2 j | `pytest tests/test_features.py` passe ; `plans_features.csv` (D1) produit sans valeur manquante. | #12 | À faire |
| T7 | M1 (Random Forest puis LightGBM) et M1-est, `GroupKFold` par gabarit, comparaison aux règles de T4 | F1 | Amine | T5, T6 | 2 | 1 j | `models/m1.joblib`, `models/m1_est.joblib`, `results/m1_metrics.json` ; F1 macro ≥ 0,85 sur les gabarits mis de côté et supérieur aux règles. | #13 | À faire |
| T8 | Jeu D2 : index candidats, gains HypoPG, confirmation réelle sur 50 cas | F2 | Wissal | T5 | 2 | 2 j | `data/d2/index_gains.csv` ≥ 3 000 paires ; écart médian HypoPG / réel documenté. | #26 | À faire |
| T9 | M2 : régression LightGBM du gain | F2 | Amine | T8 | 2 | 1 j | `models/m2.joblib` ; meilleur index retrouvé dans ≥ 70 % des cas de test ; Spearman ≥ 0,7. | #14 | À faire |
| T10 | Agent LangGraph : graphe d'états, outils, M1 et M2, vérification HypoPG, gabarits d'explication | F1, F2 | Amine | T7, T9 | 3 | 2 j | Pour Q18 sur `tpch`, l'agent renvoie une cause, une explication et l'index `lineitem (l_orderkey, l_quantity)` vérifié par HypoPG (gain > 20 %) ; aucun index réel créé. | #15 | À faire |
| T11 | API FastAPI : `/slow-queries`, `/analyze/{queryid}`, `/recommend/{queryid}`, `/estimate`, modèles chargés au démarrage | F1, F2, F3 | Wissal | T7 | 3 | 1 j | Les 4 routes répondent dans `/docs` ; `pytest tests/api` passe. | #36 | À faire |
| T12 | Interface Streamlit : E1, E2, E3 et page « Modèles » | F1, F2, F3 | Amine | T10, T11 | 3 | 2 j | Le parcours 3.4 du livrable 3 se déroule de bout en bout sur l'interface. | #16 | À faire |
| T13 | Dockerfiles API et UI, `docker-compose` complet, GitHub Actions (ruff, pytest avec `REQUIRE_DB=1`, non-régression de M1) | Infra | Wissal | T11 | 3 | 1 j | `docker compose up` lance les 3 services ; la CI est verte sur `main`. | #27 | À faire |
| T14 | Jeu de test de l'agent (24 cas, `tests/eval/cases.yaml`) et `eval.py` | F1, F2, F3 | Wissal | T10 | 3 | 2 j | `python eval.py` produit `results/metrics.json` avec les indicateurs de la section 1.9 du livrable 1. | #37 | À faire |
| T15 | M3 (régression du log du temps, `est_*` seules) et branchement sur `/estimate` | F3 | Wissal | T6, T11 | 4 | 1 j | `models/m3.joblib` ; R² ≥ 0,7 sur le log du temps ; E3 affiche l'estimation. | #28 | À faire |
| T16 | Gains réels des index proposés sur les 12 cas lents ; analyse des erreurs de M1 | F1, F2 | Amine | T14 | 4 | 1 j | Tableau des gains réels et matrice de confusion dans `results/`. | #17 | À faire |
| T17 | Démonstration et support de soutenance | – | Amine | T16 | 4 | 1 j | Diaporama prêt ; démo répétée une fois en moins de 10 min. | #18 | À faire |
| T18 | README final, fiches des modèles, rapport, gel du code (`v1.0`) | – | Wissal | T14, T15 | 4 | 1 j | README avec installation en 3 commandes ; fiches dans `docs/models/` ; étiquette `v1.0` posée. | #29 | À faire |

**Livrables de la semaine 1** (hors décompte des jours) : L1 descriptif (Amine, PR #9), L2 dataset (Wissal, PR #32, issue #23), L3 maquette (Amine, PR #19 puis correction PR #33, issue #10), L4 pipeline (Wissal, issue #24). Relectures croisées sur chaque pull request.

## 4.2 Jalons hebdomadaires

| Semaine | Jalon démontrable | Tâches | État |
| :-: | :-- | :-- | :-- |
| 1 | Dossier fusionné, base chargée, prototype en script | T1, T2, T3, T4 | ✅ Tâches fusionnées ; remise du dossier en cours (L2, L4) |
| 2 | D1 et D2 générés, M1, M1-est et M2 entraînés et évalués | T5, T6, T7, T8, T9 | À faire |
| 3 | MVP F1 + F2 par l'API et l'interface, Docker et CI au vert | T10, T11, T12, T13, T14 | À faire |
| 4 | F3, résultats mesurés, code gelé, soutenance | T15, T16, T17, T18 | À faire |

## 4.3 Chemin critique, charge et repli

- **Chemin critique** : T1 → T2 → T3 → T5 → T8 → T9 → T10 → T12, puis T14 → T16 → T17. Les quatre premières étapes sont terminées.
- **Point le plus risqué** : la génération des données (T5, T8), en semaine 2. **Repli** si elle prend du retard : 4 classes au lieu de 6, 1 500 plans, SF 0,1 uniquement (livrable 2, 2.4).
- **Charge par membre** : Amine 12 jours (T1, T4, T6, T7, T9, T10, T12, T16, T17) ; Wissal 12 jours (T2, T3, T5, T8, T11, T13, T14, T15, T18). **Écart : 0 jour.** Aucune tâche ne dépasse 2 jours.
- **Dépendances entre membres à surveiller** : T7 (Amine) attend T5 (Wissal) ; T9 (Amine) attend T8 (Wissal) ; T11 (Wissal) attend T7 (Amine) ; T12 (Amine) attend T11 (Wissal). En attendant, chacun avance sur ses tâches indépendantes : T6 pendant T5, les gabarits de T14 pendant T10.

## 4.4 Leçons de la semaine 1, intégrées au plan

| Constat | Conséquence pour la suite |
| :-- | :-- |
| `pg_stat_statements` perd ses statistiques après un arrêt brutal du conteneur (1er décembre). | Arrêter la base par `docker compose stop` avant d'éteindre le poste ; relancer `scripts/run_workload.py` après tout arrêt brutal. À écrire dans le README (T18). |
| Le `queryid` dépend des OID des tables. | Après tout rechargement par `load_tpch.py`, relancer `run_workload.py` (vérifié par `test_queryid_a_jour`). |
| Les `EXPLAIN` et les tests exécutés en administrateur entrent dans le classement lu par l'agent. | Sessions de service et tests en `pg_stat_statements.track = 'none'` (T3, PR #35) ; l'agent exclut ses propres `EXPLAIN` (T4). Pour T10 : régler `track_utility = off` pour `readonly_user`. |
| La clé primaire de `lineitem` indexe déjà `l_orderkey` ; l'exemple de la maquette était faux (gain mesuré 24 %, et non 85 %). | Exemple corrigé avec une mesure HypoPG (PR #33) ; critère de T10 réécrit en conséquence ; D2 écarte les index qui doublent une clé primaire. |
| Q17 et Q20 (sous-requêtes corrélées sur `l_partkey`) dépassent 180 s à SF 1. | Cas « index manquant » de référence pour T14 (gain HypoPG de 90 à 100 %), à évaluer sur SF 0,1 ou par `EXPLAIN` sans exécution. |
| Une pull request empilée sur une autre est fermée si la branche de base est supprimée (PR #31). | Avant de fusionner la PR du bas, passer celle du haut sur `main` (`gh pr edit N --base main`). |
| Les règles de T4 classent mal Q21 (boucles par index comptées comme une « jointure inadaptée »). | Exemple d'erreur à suivre dans la comparaison M1 / règles (T7) et l'analyse des erreurs (T16). |

---

**Critères d'acceptation (vérifiés par le relecteur)**

- [ ] Aucune tâche ne dépasse 2 jours.
- [ ] Chaque fonctionnalité du MVP a au moins une tâche, et chaque tâche a un critère de fin vérifiable.
- [ ] Le MVP est complet au plus tard en fin de semaine 3.
- [ ] Chaque membre a saisi ses propres tâches ; l'écart de charge entre membres reste inférieur à 2 jours.
- [ ] Les tâches existent comme issues GitHub.
