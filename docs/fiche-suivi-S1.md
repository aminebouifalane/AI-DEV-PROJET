# Fiche de suivi : semaine 1 (S1)

**Projet :** n° 11, agent de gestion de base de données PostgreSQL (sans modèle de langage)
**Binôme :** Amine Bouifalane (`@aminebouifalane`) et Wissal Faquih (`@wissalfaquih-dotcom`, coordinatrice)
**Mise à jour :** 2 décembre 2026 (remplace la première version, qui reposait sur un LLM local)

## Changement de cap

Le 22 novembre, le projet a abandonné le modèle de langage local (Qwen / Ollama) : la consigne du cours impose d'entraîner nos propres modèles. L'agent repose désormais sur trois modèles entraînés par nous (M1 : cause de lenteur ; M2 : gain d'un index ; M3 : temps d'exécution) et sur des gabarits de texte. Ollama a été retiré de `docker-compose.yml` et `langchain-ollama` de `requirements.txt` (PR #8).

## Réalisations

| Élément | Responsable | Résultat | PR |
| :-- | :-- | :-- | :-- |
| Mise en place (S1-1 à S1-6) | Binôme | Structure du dépôt, équipe, environnement, squelette FastAPI `/health` + test, première fiche de suivi | #1 à #6 |
| T1 : base de données | Amine | PostgreSQL 16 + `pg_stat_statements` + HypoPG ; rôle `readonly_user` (lecture seule par défaut, aucun droit de création) ; 13 tests | #8 |
| L1 : descriptif | Amine | 3 fonctionnalités, 14 composants justifiés, 6 choix de conception, indicateurs | #9 |
| T2 : données TPC-H | Wissal | `dbgen` 2.14.0 dans Docker, SF 0,1 et SF 1, empreintes SHA-256, clés primaires seules, `VACUUM FREEZE ANALYZE`, vrai `data/sample/` (l'ancien échantillon inventé est supprimé) | #30, #35 |
| T3 : charge de travail | Wissal | 22 requêtes TPC-H + `orders_skew` (30 % des commandes sur 1 % des clients), export réel de `pg_stat_statements`, `queries.jsonl` avec `queryid` vérifiés, 3 plans réels | #31 |
| L2 : dataset | Wissal | Volumes mesurés, qualité, licence vérifiée (EULA TPC 2.2), replis, jeu de test | #32 |
| L3 : maquette | Amine | Schéma Mermaid en deux vues, écrans E1 à E3, parcours ; exemple d'index corrigé par une mesure HypoPG | #19, #33 |
| T4 : prototype | Amine | Top 5, `EXPLAIN` en transaction annulée, 19 caractéristiques `est_*` / `act_*`, diagnostic par règles (référence pour M1) | #34 |
| L4 : pipeline | Wissal | 18 tâches avec issues, critères et états ; leçons de la semaine 1 | #38 |

## Difficultés rencontrées et solutions

- **Comptes Git partagés sur un seul poste** : les deux comptes sont connectés dans `gh`, et une commande bascule à la fois l'identité Git et le compte GitHub.
- **Exemple d'index faux dans la maquette** : `lineitem(l_orderkey)` double la clé primaire ; mesure HypoPG puis correction (PR #33).
- **Pollution de `pg_stat_statements`** par nos `EXPLAIN` et nos tests : sessions de service en `track = 'none'` (PR #31, #35).
- **Perte des statistiques après un arrêt brutal du conteneur** : charge relancée ; arrêt par `docker compose stop` désormais.
- **PR empilée fermée par erreur** (#31) : rouverte et redirigée vers `main`.

## Objectifs de la semaine 2

- T5 (Wissal) : générateur D1, au moins 3 000 plans étiquetés, environ 500 par classe.
- T6 (Amine) : `features.py` à environ 25 caractéristiques, avec tests.
- T7 (Amine) : M1 et M1-est, validation croisée par gabarit, F1 macro ≥ 0,85 et supérieur aux règles.
- T8 (Wissal) : D2, au moins 3 000 paires (requête, index) avec gain HypoPG, confirmation réelle sur 50 cas.
- T9 (Amine) : M2, meilleur index retrouvé dans au moins 70 % des cas.
