# Livrable 2 : dataset

**Projet n° 11 : Agent de gestion de base de données**
Rédactrice : Wissal Faquih (`@wissalfaquih-dotcom`) · Relecteur : Amine Bouifalane (`@aminebouifalane`)
Version 2 · 1er décembre 2026 · Référence : [livrable 1](1-descriptif.md) (qui fait foi en cas d'écart avec le dossier de lancement)

> Le projet utilise deux familles de données : **la base analysée**, une base dérivée de TPC-H que nous générons et chargeons nous-mêmes, et **les données d'entraînement des modèles** (D1 et D2), que nous produisons à partir de cette base. Comme nous introduisons volontairement chaque défaut dans les requêtes générées, l'étiquette de chaque exemple est connue dès sa création.
>
> Les chiffres de la base et de la charge de travail ci-dessous sont **mesurés** sur notre poste (tâches T2 et T3). Ceux de D1 et D2 sont des **objectifs** : ces jeux seront produits en semaine 2 (T5, T8).

---

## 2.1 Description

| Rubrique | Réponse |
| :-- | :-- |
| Nom et source | **Base dérivée de TPC-H**, générée avec `dbgen` 2.14.0. Spécification : <https://www.tpc.org/tpch/>. Outil : <https://github.com/electrum/tpch-dbgen>, commit figé `32f1c1b`, compilé dans Docker par `tools/dbgen/Dockerfile`. Données d'entraînement : produites par nos scripts à partir de cette base (D1 : T5, D2 : T8). |
| Producteur ou propriétaire | Transaction Processing Performance Council (TPC) pour la spécification et `dbgen` ; base, charge de travail et jeux D1 / D2 produits par l'équipe. |
| Volume | **SF 1 (`tpch`)** : 8 tables, 8 661 245 lignes, dont 6 001 215 pour `lineitem` ; fichiers bruts 1,1 Go, base PostgreSQL 1,7 Go (avec `orders_skew`). **SF 0,1 (`tpch_sf01`)** : 866 602 lignes, dont 600 572 pour `lineitem` ; fichiers bruts 103 Mo, base 179 Mo. **Charge de travail** : 22 requêtes TPC-H + 2 requêtes sur `orders_skew`, exécutées dans les deux bases. **Entraînement (objectif)** : D1 ≥ 3 000 plans étiquetés (M1, M1-est, M3) ; D2 ≥ 3 000 paires (requête, index candidat) avec leur gain (M2). |
| Format et structure | Tables TPC-H : fichiers texte délimités par `\|` (`.tbl`), chargés par `COPY`. Plans : JSON de `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`. Charge : `data/workload/queries.jsonl` (`query_name`, `db`, `sql`, `queryid`, `status`). **D1** : `data/d1/plans/<plan_id>.json`, `plans_meta.csv` et `plans_features.csv` (`plan_id`, `template_id`, `scale`, `label`, `exec_time_ms`, caractéristiques `est_*` et `act_*`). **D2** : `data/d2/index_gains.csv` (`pair_id`, `plan_id`, `query_id`, `template_id`, `table`, `columns`, `n_distinct`, `null_frac`, `table_rows`, `node_cost_share`, `column_position`, `cost_before`, `cost_after`, `gain_pct`). |
| Langue et période couverte | Noms de colonnes et requêtes en anglais ; données synthétiques datées de 1992 à 1998. |
| Licence et droits d'usage | Voir 2.6. En résumé : outils du TPC sous leur EULA (version 2.2), qui autorise la modification et la publication de mesures dans un travail académique sans visée commerciale ; nous parlons de « base dérivée de TPC-H » et non de « résultats TPC-H ». Le dépôt `electrum/tpch-dbgen` ne contient aucun fichier de licence propre. D1 et D2 sont produits par l'équipe. |
| Données personnelles ou sensibles | Aucune : noms, adresses et téléphones sont générés aléatoirement (`Customer#000000001`…). Aucun traitement particulier n'est nécessaire. |
| Emplacement des données complètes | Non versionnées (`data/raw/`, `data/d1/`, `data/d2/` dans `.gitignore`). La base se régénère à l'identique : `bash scripts/generate_tpch.sh` (empreintes SHA-256 comparées à `scripts/tpch.sha256`), puis `python scripts/load_tpch.py`. D1 et D2 seront publiés en pièce jointe d'une release GitHub. |

### Contenu de `data/sample/` (moins de 3 Mo, versionné)

| Fichier | Contenu | Produit par | État |
| :-- | :-- | :-- | :-- |
| `schema.sql` | Schéma des 8 tables (`pg_dump`), clés primaires, aucun index secondaire | `scripts/make_sample.sh` (T2) | Présent |
| `tables/<table>_100.csv` | 100 premières lignes de chaque table, triées par clé (5 pour `region`, 25 pour `nation`) | `scripts/make_sample.sh` (T2) | Présent |
| `queries/q01.sql` à `q22.sql`, `s01.sql`, `s02.sql` | Les 24 requêtes de la charge, paramètres fixés | `scripts/run_workload.py` (T3) | Présent |
| `pg_stat_statements_sample.csv` | Export réel de `pg_stat_statements` après la charge (46 requêtes) | `scripts/run_workload.py` (T3) | Présent |
| `plans/q03_explain.json`, `q09_explain.json`, `q18_explain.json` | Trois plans réels `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` sur SF 1 | `scripts/run_workload.py` (T3) | Présent |
| `training/plans_features_sample.csv` | 120 lignes de D1 (20 par classe) | T5 / T6 | Semaine 2 |
| `training/index_gains_sample.csv` | 100 lignes de D2 | T8 | Semaine 2 |

Le contenu de l'échantillon est vérifié automatiquement par `tests/test_sample.py` et `tests/test_workload.py` : nombre de lignes, en-têtes, absence de valeur vide, de BOM et de données inventées, plans valides, taille totale.

### Base analysée : volumes exacts

| Table | SF 0,1 (`tpch_sf01`) | SF 1 (`tpch`) | Clé primaire (seul index) |
| :-- | --: | --: | :-- |
| `region` | 5 | 5 | `r_regionkey` |
| `nation` | 25 | 25 | `n_nationkey` |
| `part` | 20 000 | 200 000 | `p_partkey` |
| `supplier` | 1 000 | 10 000 | `s_suppkey` |
| `partsupp` | 80 000 | 800 000 | `(ps_partkey, ps_suppkey)` |
| `customer` | 15 000 | 150 000 | `c_custkey` |
| `orders` | 150 000 | 1 500 000 | `o_orderkey` |
| `lineitem` | 600 572 | 6 001 215 | `(l_orderkey, l_linenumber)` |
| **Total** | **866 602** | **8 661 245** | |
| `orders_skew` (ajoutée) | 150 000 | 1 500 000 | `o_orderkey` |

Ces volumes sont vérifiés à chaque chargement par `load_tpch.py` (échec au moindre écart) et par `tests/db/test_t2_tpch.py`. Après chargement : `VACUUM (FREEZE, ANALYZE)`, pour que l'autovacuum ne modifie pas les plans pendant la génération de D1.

### Charge de travail (T3)

`scripts/run_workload.py` remet `pg_stat_statements` à zéro, exécute les 22 requêtes TPC-H (paramètres de validation de la spécification) et 2 requêtes sur `orders_skew` dans les deux bases (SF 0,1 : 1 à 5 appels par requête, graine fixe ; SF 1 : 1 appel ; délai maximal de 180 s), exporte `pg_stat_statements` et écrit `data/workload/queries.jsonl`. Pour chaque requête, ce fichier donne un exemplaire exécutable avec de vraies valeurs et son `queryid`, calculé par PostgreSQL puis vérifié dans l'export : c'est ce que l'agent utilise pour lancer `EXPLAIN ANALYZE` (livrable 1, 1.8, point 1).

Mesures sur notre poste :

- SF 0,1 : 24 requêtes sur 24 terminées. Q20 (34,2 s) et Q17 (26,4 s) sont de loin les plus lentes.
- SF 1 : 22 requêtes sur 24 terminées ; Q17 et Q20 dépassent 180 s. La plus lente des requêtes terminées est Q18 (8,0 s), devant Q1 (5,5 s) et Q3 (5,2 s).
- Q17 et Q20 contiennent des sous-requêtes corrélées sur `lineitem` filtrées par `l_partkey`, colonne sans index : ce sont des cas réels de la classe « index manquant ».

### Données d'entraînement (semaine 2)

**D1 (M1, M1-est, M3) : T5 puis T6**

- 30 gabarits de requêtes sur TPC-H, déclinés avec des paramètres tirés au hasard (graine fixe), aux deux facteurs d'échelle.
- Chaque plan reçoit un défaut introduit volontairement, qui fixe son étiquette :

| Classe | Défaut introduit |
| :-- | :-- |
| `index_manquant` | Index utile supprimé avant la mesure |
| `tri_disque` | `work_mem` réduit pour forcer un tri sur disque |
| `jointure_inadaptee` | Jointure forcée en boucles imbriquées (`enable_hashjoin` et `enable_mergejoin` désactivés) |
| `mauvaise_estimation` | Statistiques faussées (`ALTER TABLE … SET STATISTICS` et `ANALYZE` partiel) ; requêtes sur `orders_skew` |
| `fonction_colonne` | Filtre du type `WHERE lower(col) = …` qui empêche l'usage d'un index |
| `saine` | Aucun défaut ; les bons index sont créés avant la mesure, puisque la base est chargée sans index secondaire |

- Seules les combinaisons gabarit / défaut compatibles sont générées. Chaque défaut est appliqué dans une session ou une transaction isolée, puis annulé.
- Environ 500 plans par classe, soit au moins 3 000 plans. Chaque plan est enregistré avec son plan estimé (`EXPLAIN`) et son plan mesuré (`EXPLAIN ANALYZE`) ; `exec_time_ms` est la cible de M3.
- `features.py` (T6) sépare les caractéristiques **`est_*`** (plan estimé seul) et **`act_*`** (mesurées par `ANALYZE`). M1 utilise les deux ; **M1-est et M3 n'utilisent que `est_*`**, pour éviter toute fuite d'information (livrable 1, 1.8, point 3).

**D2 (M2) : T8**

- Pour chaque requête lente de D1, les colonnes candidates (`WHERE`, `JOIN`, `ORDER BY`) sont extraites avec sqlglot. On en tire des index simples et composés de 2 colonnes, en écartant ceux que la clé primaire couvre déjà en tête (voir 2.2).
- Chaque candidat est créé virtuellement avec HypoPG, puis : `gain_pct = (cost_before − cost_after) / cost_before × 100`, sur les coûts de `EXPLAIN (FORMAT JSON)`, avec `hypopg_reset()` après chaque candidat.
- Au moins 3 000 paires. Sur 50 cas, l'index est réellement créé, mesuré avec `EXPLAIN ANALYZE`, puis supprimé (rôle administrateur) ; l'écart médian entre HypoPG et la réalité est documenté.

## 2.2 Qualité constatée sur l'échantillon

- **Valeurs manquantes et doublons** : aucun. Les 61 colonnes sont `NOT NULL`, les clés primaires garantissent l'unicité, et les tests vérifient l'absence de valeur vide dans l'échantillon.
- **Volumes** : conformes à l'octet près à la spécification ; deux générations successives donnent des fichiers identiques (mêmes empreintes SHA-256).
- **Distribution uniforme** : TPC-H répartit les valeurs uniformément, alors que les bases réelles ont des valeurs très fréquentes qui piègent l'optimiseur. Nous ajoutons donc `orders_skew`, où 30 % des commandes appartiennent à 1 % des clients. Mesuré : **30,5 %** (SF 0,1) et **30,7 %** (SF 1). À SF 1, ces 1 500 clients très actifs ne tiennent pas dans les 100 valeurs fréquentes (MCV) que garde PostgreSQL : l'optimiseur sous-estime le nombre de lignes, ce qui donne des cas réels de « mauvaise estimation ».
- **Index implicites des clés primaires** : `lineitem(l_orderkey, …)` et `partsupp(ps_partkey, …)` rendent déjà indexées `l_orderkey` et `ps_partkey` en tête d'index. Un index sur ces seules colonnes double la tête de la clé primaire : HypoPG ne lui attribue qu'un gain limité (24,0 % pour `lineitem (l_orderkey)` sur Q18 à SF 1, contre 43,9 % pour `lineitem (l_orderkey, l_quantity)`). D2 écarte ces doublons et le jeu de test de l'agent en tient compte.
- **Risque de fuite de données** : les plans d'un même gabarit se ressemblent beaucoup. Le découpage entraînement / test se fait **par gabarit** (`GroupKFold`) : 6 gabarits sur 30, choisis pour couvrir les 6 classes, ne servent jamais à l'entraînement.
- **Risque de biais** : les défauts sont introduits par nos soins, donc plus nets que dans la réalité. Les 24 cas du jeu de test (2.5), écrits hors gabarits, et les 22 requêtes TPC-H d'origine servent à vérifier que les modèles se généralisent.
- **Classes équilibrées** par construction, environ 500 plans chacune.
- **Temps dépendants de la machine** : M3 est entraîné et évalué sur la même machine (Windows, Docker Desktop, PostgreSQL 16.16) ; nous l'indiquons avec ses résultats.
- **Requêtes trop longues** : à SF 1, Q17 et Q20 dépassent 180 s et n'apparaissent pas dans `pg_stat_statements`, qui n'enregistre que les exécutions terminées. Elles restent dans `queries.jsonl` (`status: timeout`) et sont analysables par `EXPLAIN` sans exécution.

## 2.3 Justification

| Fonctionnalité | Données utilisées | En quoi elles suffisent |
| :-- | :-- | :-- |
| F1 | `pg_stat_statements` et `queries.jsonl` (classement et exemplaires exécutables) ; D1 (≥ 3 000 plans étiquetés, 6 classes) | Chaque classe a environ 500 exemples aux étiquettes certaines, assez pour entraîner un classifieur à arbres et l'évaluer sur des gabarits jamais vus. |
| F2 | D2 (≥ 3 000 paires requête / index avec gain mesuré) ; `pg_stats` et `information_schema` | La cible (gain de coût estimé) est mesurée objectivement par HypoPG ; les caractéristiques (sélectivité, taille de table, part du coût) existent pour toute nouvelle requête. |
| F3 | D1 : caractéristiques `est_*` du plan estimé et `exec_time_ms` mesuré | Chaque plan de D1 a son temps réel : c'est directement la cible de la régression, sans collecte supplémentaire. |

## 2.4 Alternatives de repli

1. **Réduction du périmètre** (premier repli, en cas de retard de T5 ou T8) : 4 classes au lieu de 6, 1 500 plans, SF 0,1 uniquement. La base et les scripts restent les mêmes.
2. **Changement de base** : **Pagila**, portage PostgreSQL de la base exemple Sakila (location de DVD), sous licence PostgreSQL : <https://github.com/devrimgunduz/pagila> (lien vérifié le 1er décembre 2026). Une quinzaine de tables principales et quelques dizaines de milliers de lignes ; les tables seraient grossies avec `generate_series` et les 30 gabarits réécrits pour ce schéma.
   Ce que nous perdons : les 22 requêtes de référence, un volume bien plus faible (donc des écarts de temps moins marqués), et environ un jour de réécriture des gabarits.

## 2.5 Jeu de test et évaluation des modèles

- **Test des modèles** : 6 gabarits sur 30 sont mis de côté (environ 600 plans pour M1 et M3, environ 600 paires pour M2) et ne servent jamais à l'entraînement.
- **Jeu de test de l'agent** (24 cas, `tests/eval/cases.yaml`, T14) : 12 requêtes lentes écrites à la main hors gabarits, avec la cause et l'index attendus, et 12 requêtes saines ou d'estimation pour F3. Candidats déjà identifiés : Q3, Q9, Q18 et Q21 (prévues par le dossier), Q17 et Q20 (index manquant sur `l_partkey`, mesuré en T3), et les requêtes sur `orders_skew` (mauvaise estimation). Rédaction : Wissal ; vérification des index attendus par mesure réelle : Amine (T16).
- **Indicateurs et objectifs** (livrable 1, 1.9) :

| Élément | Indicateur | Objectif |
| :-- | :-- | :-- |
| M1 | F1-score macro sur les 6 gabarits mis de côté | ≥ 0,85, et supérieur à notre méthode à règles (T4) |
| M2 | Part des requêtes où le meilleur index prédit est le vrai meilleur ; Spearman entre gain prédit et mesuré | ≥ 70 % ; ≥ 0,7 |
| M3 | R² sur le logarithme du temps ; erreur relative médiane | ≥ 0,7 ; ≤ 50 % |
| Agent | Cause correcte sur les 12 cas lents | ≥ 9 sur 12 |
| Agent | Gain de temps réel médian après création des index proposés | ≥ 50 % |
| Agent | Modifications de structure exécutées | 0 |

## 2.6 Licence et droits d'usage

- **Outils du TPC** : la spécification et `dbgen` sont distribués gratuitement sous l'EULA du TPC (version 2.2, <https://www.tpc.org/TPC_Documents_Current_Versions/txt/eula.txt>). Ce que nous en retenons :
  - la licence est restreinte, non exclusive et révocable ; l'usage se fait sur des machines sous notre contrôle (clause 3) ;
  - la modification du logiciel est autorisée (clause 4(b)) ;
  - la publication de mesures obtenues avec ces outils est autorisée dans un travail académique ou de recherche **qui n'affiche aucune position commerciale** (clause 4(c)(2)), ce qui est notre cas.
- **Nommage** : la politique d'usage loyal du TPC réserve le nom des benchmarks aux résultats officiels audités et impose le préfixe « dérivé de » pour un travail dérivé. Nous écrivons donc « base dérivée de TPC-H » et nous ne présentons jamais nos mesures comme des « résultats TPC-H ».
- **Dépôt `electrum/tpch-dbgen`** : il ne contient aucun fichier de licence propre ; nous considérons donc que l'EULA du TPC s'applique. Nous ne redistribuons pas `dbgen` : notre Dockerfile le télécharge et le compile au moment de la construction de l'image, à un commit figé.
- **Données générées** : l'EULA ne contient pas de clause sur les données produites par `dbgen`. Nous ne versionnons qu'un extrait de 100 lignes par table (environ 110 Ko), utile à la lecture du projet ; la base complète n'est jamais publiée et se régénère à l'identique.
- **D1, D2 et la charge de travail** : produits par l'équipe, librement réutilisables dans le cadre du cours.
- **Repli Pagila** : licence PostgreSQL, compatible avec un usage pédagogique.

---

**Critères d'acceptation (vérifiés par le relecteur)**

- [ ] L'échantillon est dans `data/sample/` et s'ouvre sans erreur.
- [ ] La licence autorise l'usage dans un projet de cours.
- [ ] Les données personnelles éventuelles sont anonymisées ou remplacées par des données fictives.
- [ ] Chaque fonctionnalité du MVP est couverte par la justification.
- [ ] L'alternative de repli est réellement accessible (lien vérifié).
- [ ] Le jeu de test est défini, même partiellement rédigé.
