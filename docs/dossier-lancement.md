# Dossier de lancement (semaine 1) — Projet n° 11 : Agent de gestion de base de données

> **Statut de ce document (2 décembre 2026).** Ce dossier de lancement, version 2 du 22 novembre (sans LLM), remplace la version 1 du 9 novembre (Qwen / Ollama). Il est conservé tel qu'il a été rédigé au lancement. **Les livrables de [`docs/semaine1/`](semaine1/README.md) font foi** en cas d'écart, en particulier :
>
> - le [livrable 1](semaine1/1-descriptif.md) corrige ce dossier sur 4 points (section 1.8 : exemplaires de requêtes pour `EXPLAIN ANALYZE`, gain HypoPG = gain de coût estimé, variante M1-est sans fuite d'information, lecture seule garantie par les droits) ;
> - le [livrable 2](semaine1/2-dataset.md) remplace les volumes prévus par les volumes **mesurés** (8 661 245 lignes à SF 1) et documente la licence d'après l'EULA du TPC ;
> - le [livrable 3](semaine1/3-maquette.md) corrige l'exemple du parcours 3.4 : l'index `lineitem(l_orderkey)` double la clé primaire (gain HypoPG mesuré 24 %, et non 85 %) ; l'exemple retenu est `lineitem (l_orderkey, l_quantity)` (43,9 %) ;
> - le [livrable 4](semaine1/4-pipeline.md) donne l'état réel des tâches, les numéros d'issues, le critère de T10 revu et les leçons de la semaine 1.


Version 2 · 22 novembre 2026 · Binôme : Amine Bouifalane, Wissal Faquih

> **Changement par rapport à la version 1 :** le projet n'utilise plus de modèle de langage pré-entraîné (Qwen / Ollama). Toutes les décisions de l'agent reposent sur **trois modèles de machine learning que nous entraînons nous-mêmes** sur des données que nous générons. La génération de SQL à partir du langage naturel (qui exigeait un LLM) est retirée et remplacée par la prédiction du temps d'exécution.

## Notre répartition

| Livrable | Rédacteur | Relecteur | Fichier dans le dépôt |
| :---- | :---- | :---- | :---- |
| 1\. Descriptif du projet | Amine Bouifalane | Wissal Faquih | `docs/semaine1/1-descriptif.md` |
| 2\. Dataset | Wissal Faquih | Amine Bouifalane | `docs/semaine1/2-dataset.md` \+ `data/sample/` |
| 3\. Maquette globale | Amine Bouifalane | Wissal Faquih | `docs/semaine1/3-maquette.md` \+ `docs/semaine1/img/` |
| 4\. Pipeline des tâches | Wissal Faquih (consolidation) | Amine Bouifalane | `docs/semaine1/4-pipeline.md` |

Répartition conforme au modèle « 2 étudiants » : membre A (Amine) = livrables 1 et 3, membre B (Wissal) = livrables 2 et 4. Chaque membre saisit lui-même ses tâches dans le livrable 4.

**Circuit GitHub** : branches `semaine1/descriptif`, `semaine1/dataset`, `semaine1/maquette`, `semaine1/pipeline` ; une pull request par livrable, approuvée par le relecteur avant fusion sur `main` ; étiquette `semaine1-remis` posée par Wissal sur le dernier commit.

---

## Livrable 1 : descriptif du projet mis à jour

Rédacteur : Amine Bouifalane   Relecteur : Wissal Faquih   Fichier : `docs/semaine1/1-descriptif.md`

**1.1 Contexte et problème**
Dans une équipe de développement, les lenteurs d'une application viennent souvent de quelques requêtes SQL mal écrites ou privées d'index. Aujourd'hui, le développeur ou le DBA doit repérer ces requêtes à la main dans `pg_stat_statements`, lancer `EXPLAIN ANALYZE`, lire un plan d'exécution parfois long de plusieurs centaines de lignes, puis deviner quel index créer et le tester. Ce travail demande une expertise que peu de développeurs ont, et il est rarement fait avant qu'un incident se produise.

**1.2 Objectif** : un agent qui repère automatiquement les requêtes SQL les plus coûteuses d'une base PostgreSQL, identifie la cause de leur lenteur grâce à un modèle que nous avons entraîné, et propose l'index au meilleur gain prédit, vérifié avant toute modification de la base.

**1.3 Utilisateurs cibles et scénario d'usage principal**
Utilisateurs : développeurs back-end et DBA juniors qui maintiennent une base PostgreSQL.
Scénario principal :
1. L'utilisateur ouvre l'interface ; l'agent est connecté à la base avec un rôle en lecture seule.
2. L'agent affiche les 10 requêtes les plus coûteuses (temps total, temps moyen, nombre d'appels) et, pour chacune, la cause probable prédite par le modèle M1.
3. L'utilisateur clique sur une requête : l'agent exécute `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`, extrait les caractéristiques du plan, et le modèle M1 donne la cause (avec un score de confiance) ; l'agent rédige le diagnostic en français à partir de gabarits remplis avec les chiffres du plan.
4. Si la cause relève d'un index, l'agent liste les index candidats, le modèle M2 prédit le gain de chacun, et le meilleur est vérifié par un index hypothétique (HypoPG, aucune écriture réelle) : coût avant / après affiché.
5. L'utilisateur copie le script `CREATE INDEX` proposé ; il reste seul à décider de l'appliquer.
Scénario secondaire : avant de mettre une nouvelle requête en production, l'utilisateur la colle dans l'interface ; le modèle M3 estime son temps d'exécution à partir du plan `EXPLAIN` (sans l'exécuter) et M1 signale un risque de lenteur.

**1.4 Fonctionnalités du MVP** (binôme : 3 fonctionnalités)

| N° | Fonctionnalité | Ce que l'utilisateur voit ou obtient | Priorité |
| :---- | :---- | :---- | :---- |
| F1 | Détection et diagnostic des requêtes lentes (modèle M1) | Le tableau des 10 requêtes les plus coûteuses ; pour chacune, la cause prédite parmi 6 classes avec un score de confiance, les 3 caractéristiques du plan qui ont le plus pesé, et une explication en français de 3 à 5 lignes. | Indispensable |
| F2 | Recommandation d'index par prédiction du gain (modèle M2) | Les index candidats classés par gain prédit ; le meilleur vérifié par HypoPG (coût avant / après, gain en %) ; un index n'est proposé que si le gain vérifié dépasse 20 %. | Indispensable |
| F3 | Estimation du temps d'exécution avant exécution (modèle M3) | Pour une requête collée par l'utilisateur : temps estimé (en ms, avec une fourchette) et alerte si la requête risque d'être lente, sans l'exécuter. | Souhaitable |

**1.5 Services et composants techniques**

| Service ou composant | Rôle dans le projet | Technologie choisie | Pourquoi ce choix |
| :---- | :---- | :---- | :---- |
| Modèle M1 (ML, entraîné par nous) | Classer la cause de lenteur d'un plan parmi 6 classes : index manquant, tri sur disque, jointure inadaptée, mauvaise estimation des statistiques, fonction sur colonne filtrée, requête saine | Random Forest puis LightGBM (scikit-learn / LightGBM), sur environ 25 caractéristiques extraites du plan JSON | Données tabulaires de taille moyenne : les arbres de décision y sont performants, rapides à entraîner sur CPU et interprétables (importance des caractéristiques). |
| Modèle M2 (ML, entraîné par nous) | Prédire le gain d'un index candidat pour une requête | Régression LightGBM (cible : gain mesuré avec HypoPG, en %) | Le gain dépend de règles non linéaires (sélectivité, taille de table, part du coût) que la régression par arbres capte bien ; HypoPG fournit des milliers d'exemples étiquetés en quelques minutes. |
| Modèle M3 (ML, entraîné par nous) | Prédire le temps d'exécution réel à partir du plan estimé (`EXPLAIN` sans `ANALYZE`) | Régression LightGBM sur le logarithme du temps | Réutilise les caractéristiques de M1 ; le logarithme gère des temps allant de 1 ms à plusieurs dizaines de secondes. |
| Pipeline d'entraînement | Générer les données, extraire les caractéristiques, entraîner, évaluer, sauvegarder | Python : générateur de requêtes, `features.py`, scripts `train_m1.py` / `train_m2.py` / `train_m3.py` ; modèles enregistrés en `.joblib` avec leurs métriques en JSON | Entraînement reproductible en une commande (graine fixe), modèles légers (quelques Mo) chargés par l'API au démarrage. |
| Base de données (SGBD) | Base analysée et source des plans | PostgreSQL 16 avec `pg_stat_statements` et HypoPG ; schéma et statistiques lus dans `information_schema` et `pg_stats` | `pg_stat_statements` donne le classement des requêtes ; HypoPG permet de tester un index sans le créer. |
| Outils appelés par l'agent | Actions concrètes sur la base | `get_slow_queries`, `get_schema`, `run_explain`, `extract_features`, `list_index_candidates` (sqlglot), `test_hypothetical_index` (Python, psycopg 3) | Chaque outil fait une seule chose et est testable isolément ; aucun outil ne peut modifier la structure de la base. |
| Orchestration de l'agent | Enchaîner les étapes et décider selon les prédictions | LangGraph (graphe d'états : détection → diagnostic M1 → candidats → gain M2 → vérification HypoPG → rapport) | Graphe explicite, avec des branches selon la cause prédite, facile à tester et à expliquer. |
| Génération des explications | Rédiger le diagnostic en français | Gabarits de texte remplis avec la classe prédite, la confiance et les chiffres du plan | Aucun modèle de langage nécessaire ; texte déterministe et vérifiable. |
| API | Exposer l'agent | FastAPI (`/slow-queries`, `/analyze/{queryid}`, `/recommend/{queryid}`, `/estimate`) | Imposé par le cadrage ; validation des entrées avec Pydantic et documentation OpenAPI automatique. |
| Interface | Écrans pour l'utilisateur | Streamlit | Interface en Python pur, rapide à construire pour un binôme. |
| Conteneur et intégration continue | Déploiement et tests | Docker, Docker Compose (postgres avec HypoPG + api + ui), GitHub Actions | Imposé par le cadrage ; la CI lance ruff, pytest contre un service PostgreSQL et un test de non-régression des modèles (F1-score minimal). |

**1.6 Hors périmètre**
- Utilisation d'un modèle de langage pré-entraîné (LLM) et génération de SQL à partir du langage naturel.
- Application automatique d'un index ou de toute modification de structure (`CREATE`, `ALTER`, `DROP`) : l'agent propose, l'humain applique.
- SGBD autres que PostgreSQL.
- Réglage des paramètres du serveur (`work_mem`, `shared_buffers`…), partitionnement, réplication.
- Surveillance continue en production, alertes, authentification de l'interface.

**1.7 Écart avec la fiche du catalogue**
La fiche liste cinq fonctions. « Analyse les requêtes », « détecte les requêtes lentes » et « explique les problèmes de performance » forment F1, réalisée par un classifieur entraîné (M1). « Propose des index » devient F2, où un modèle de régression (M2) classe les index candidats et HypoPG vérifie le meilleur avant toute proposition, ce qui répond au point clé « prudence avant toute modification de structure ». « Génère des requêtes SQL » est retirée : elle exige un modèle de langage, que la consigne du cours (entraîner notre propre modèle) exclut en 4 semaines. Nous la remplaçons par F3, l'estimation du temps d'exécution (M3), qui réutilise les mêmes données. Le projet est limité à PostgreSQL.

**Critères d'acceptation (vérifiés par le relecteur)**

- [ ] Le problème et l'utilisateur sont compréhensibles sans le catalogue.
- [ ] Le nombre de fonctionnalités correspond à la taille de l'équipe.
- [ ] Chaque fonctionnalité est démontrable (pas de formulation vague comme « améliorer »).
- [ ] Chaque composant technique a une justification d'une ligne.
- [ ] Le hors périmètre est rempli.

---

## Livrable 2 : dataset

Rédacteur : Wissal Faquih   Relecteur : Amine Bouifalane   Fichiers : `docs/semaine1/2-dataset.md` \+ `data/sample/`

Le projet utilise deux familles de données : **la base analysée** (TPC-H) et **les données d'entraînement des modèles**, que nous générons nous-mêmes à partir de cette base. Comme nous introduisons volontairement chaque défaut dans les requêtes générées, l'étiquette de chaque exemple est connue dès sa création.

**2.1 Description**

| Rubrique | Réponse |
| :---- | :---- |
| Nom et source (lien) | Base dérivée de TPC-H, générée avec `dbgen` : spécification sur https://www.tpc.org/tpch/ ; outil `dbgen` : https://github.com/electrum/tpch-dbgen. Données d'entraînement : générées par notre script `training/generate_queries.py` sur cette base. |
| Producteur ou propriétaire | Transaction Processing Performance Council (TPC) pour l'outil ; données et jeux d'entraînement produits par l'équipe |
| Volume (nombre de fichiers, lignes, pages, taille) | **Base** : facteur d'échelle 1 (8 tables, environ 8,6 millions de lignes, 1 Go en CSV) et facteur 0,1 (860 000 lignes, 100 Mo) pour générer vite de nombreux plans. 22 requêtes de référence. **Entraînement** : jeu D1 d'au moins 3 000 plans étiquetés (M1 et M3) ; jeu D2 d'au moins 3 000 paires (requête, index candidat) avec leur gain mesuré (M2). |
| Format et structure (PDF, CSV, JSON, logs, images ; colonnes principales) | Tables TPC-H : CSV délimités par `|` (`region`, `nation`, `customer`, `supplier`, `part`, `partsupp`, `orders`, `lineitem`). Plans : JSON de `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`. **D1** (`plans_features.csv`) : `plan_id`, `template_id`, `scale`, environ 25 caractéristiques (`n_seq_scan`, `max_seq_scan_rows`, `rows_removed_ratio`, `est_actual_rows_ratio`, `sort_disk_kb`, `n_nested_loop`, `shared_blks_read`, `total_cost`…), `label` (6 classes), `exec_time_ms`. **D2** (`index_gains.csv`) : `query_id`, `table`, `columns`, `n_distinct`, `null_frac`, `table_rows`, `node_cost_share`, `column_position`, `gain_pct`. |
| Langue et période couverte | Noms de colonnes et requêtes en anglais ; données synthétiques datées de 1992 à 1998 |
| Licence et droits d'usage | Outils distribués gratuitement par le TPC sous leur licence (EULA) : usage libre en enseignement et en recherche. Seule restriction : ne pas publier nos mesures sous le nom « résultats TPC-H » (réservé aux résultats audités) ; nous parlerons de « base dérivée de TPC-H ». Jeux D1 et D2 : produits par l'équipe, librement réutilisables. |
| Données personnelles ou sensibles, et traitement prévu | Aucune : noms de clients et adresses générés aléatoirement (`Customer#000000001`…). |
| Emplacement des données complètes | Non versionnées : base régénérée à l'identique par `scripts/generate_tpch.sh` (graine fixe) et chargée au démarrage du conteneur ; D1 et D2 régénérés par `make data` et publiés en pièce jointe d'une release GitHub. |

**Contenu de `data/sample/`** (moins de 3 Mo au total, produit par `scripts/make_sample.sh`) :
- `schema.sql` : schéma complet des 8 tables (clés primaires, sans index secondaires) ;
- `tables/<table>_100.csv` : 100 premières lignes de chaque table (8 fichiers) ;
- `queries/q01.sql` à `q22.sql` : les 22 requêtes de référence avec paramètres fixés ;
- `pg_stat_statements_sample.csv` : export réel d'environ 100 lignes après une exécution de la charge ;
- `plans/q03_explain.json`, `plans/q09_explain.json`, `plans/q18_explain.json` : trois plans d'exécution réels ;
- `training/plans_features_sample.csv` : 120 lignes de D1 (20 par classe) ;
- `training/index_gains_sample.csv` : 100 lignes de D2.

**Génération des données d'entraînement**
- **D1 (M1 et M3)** : 30 gabarits de requêtes sur TPC-H. Chaque gabarit est décliné avec des paramètres tirés au hasard et un défaut introduit volontairement : suppression d'un index (classe « index manquant »), `work_mem` réduit pour forcer un tri sur disque, statistiques volontairement faussées par `ALTER TABLE … SET STATISTICS` et `ANALYZE` partiel (« mauvaise estimation »), filtre de type `WHERE lower(col) = …` (« fonction sur colonne »), jointure forcée en boucles imbriquées (« jointure inadaptée »), ou aucun défaut (« requête saine »). Environ 500 plans par classe.
- **D2 (M2)** : pour chaque requête lente de D1, les index candidats (colonnes des `WHERE`, `JOIN`, `ORDER BY`, simples et composés de 2 colonnes) sont créés un par un avec HypoPG ; le gain est `(coût avant − coût après) / coût avant`. Une partie des gains est confirmée par création réelle de l'index pour vérifier que l'estimation HypoPG est fiable.

**2.2 Qualité constatée sur l'échantillon**
- Aucune valeur manquante et aucun doublon dans TPC-H : les données sont générées et les contraintes de clés respectées.
- Distribution uniforme des valeurs : la réalité présente des valeurs très fréquentes qui piègent l'optimiseur. Pour couvrir ce cas, nous ajoutons une table `orders_skew` où 30 % des commandes appartiennent à 1 % des clients.
- **Risque de fuite de données** : des plans issus du même gabarit se ressemblent beaucoup. Le découpage entraînement / test se fait **par gabarit** (validation croisée groupée, `GroupKFold`) : 6 gabarits sur 30 ne servent jamais à l'entraînement.
- **Risque de biais** : les défauts sont introduits par nos soins, donc plus nets que dans la réalité. Les 24 cas du jeu de test (2.5) et les 22 requêtes TPC-H d'origine servent à vérifier que les modèles se généralisent hors de nos gabarits.
- Classes équilibrées par construction (environ 500 plans chacune).
- Les temps mesurés dépendent de la machine : M3 est entraîné et évalué sur la même machine, et nous l'indiquons dans les résultats.

**2.3 Justification**

| Fonctionnalité | Données utilisées | En quoi elles suffisent |
| :---- | :---- | :---- |
| F1 | `pg_stat_statements` (classement) + D1 (3 000 plans étiquetés, 6 classes) | Chaque classe a environ 500 exemples aux étiquettes certaines, assez pour entraîner un classifieur à arbres et l'évaluer sur des gabarits jamais vus. |
| F2 | D2 (3 000 paires requête / index avec gain mesuré) + `pg_stats` | La cible (gain) est mesurée objectivement par HypoPG ; les caractéristiques (sélectivité, taille, part du coût) sont disponibles pour toute nouvelle requête. |
| F3 | D1 : caractéristiques du plan estimé + `exec_time_ms` mesuré | Chaque plan de D1 a son temps réel : c'est directement la cible de la régression, sans collecte supplémentaire. |

**2.4 Alternative de repli**
Base **Pagila** (portage PostgreSQL de la base exemple Sakila : location de DVD), https://github.com/devrimgunduz/pagila — 15 tables, environ 50 000 lignes. Les gabarits de requêtes seraient réécrits pour ce schéma et les tables grossies avec `generate_series`.
Ce que nous perdons : pas de requêtes de référence, volume plus faible donc écarts de temps moins marqués, et réécriture des 30 gabarits (environ 1 jour).

**2.5 Jeu de test et évaluation des modèles**
- **Test des modèles** : 6 gabarits sur 30 sont mis de côté (environ 600 plans pour M1 et M3, environ 600 paires pour M2), jamais vus à l'entraînement.
- **Jeu de test de l'agent (24 cas, `tests/eval/cases.yaml`)** : 12 requêtes lentes écrites à la main hors gabarits (dont Q3, Q9, Q18, Q21 de TPC-H) avec la cause et l'index attendus, et 12 requêtes saines ou d'estimation pour F3. Rédaction : Wissal ; vérification des index attendus par mesure réelle : Amine.
- **Indicateurs et objectifs** :
  - M1 : F1-score macro ≥ 0,85 sur les gabarits mis de côté, et supérieur à une méthode à base de règles écrite par nous (référence de comparaison) ;
  - M2 : le meilleur index prédit est le vrai meilleur dans au moins 70 % des cas ; corrélation de Spearman ≥ 0,7 entre gain prédit et gain mesuré ;
  - M3 : erreur médiane relative ≤ 50 % et R² ≥ 0,7 sur le logarithme du temps ;
  - agent : cause correcte sur au moins 9 des 12 cas lents ; gain réel médian ≥ 50 % après création des index proposés ; aucune modification de structure exécutée.

**Critères d'acceptation (vérifiés par le relecteur)**

- [ ] L'échantillon est dans `data/sample/` et s'ouvre sans erreur.
- [ ] La licence autorise l'usage dans un projet de cours.
- [ ] Les données personnelles éventuelles sont anonymisées ou remplacées par des données fictives.
- [ ] Chaque fonctionnalité du MVP est couverte par la justification.
- [ ] L'alternative de repli est réellement accessible (lien vérifié).
- [ ] Le jeu de test est défini, même partiellement rédigé.

---

## Livrable 3 : maquette globale

Rédacteur : Amine Bouifalane   Relecteur : Wissal Faquih   Fichiers : `docs/semaine1/3-maquette.md` \+ `docs/semaine1/img/`

**3.1 Schéma d'architecture**

```mermaid
flowchart LR
    subgraph HORS_LIGNE[Entraînement hors ligne]
        GEN[Générateur de requêtes défectueuses] -->|plans JSON| FEAT1[Extraction des caractéristiques]
        HYP1[Mesure des gains HypoPG] --> D2[(Jeu D2)]
        FEAT1 --> D1[(Jeu D1)]
        D1 --> TR[Entraînement et évaluation]
        D2 --> TR
        TR --> MOD[Modèles M1, M2, M3 en .joblib]
    end

    U[Utilisateur] --> UI[Interface Streamlit]
    UI -->|requête HTTP| API[API FastAPI]

    subgraph AGENT[Agent LangGraph]
        ORCH[Orchestrateur] --> T1[get_slow_queries]
        ORCH --> T3[run_explain]
        ORCH --> T6[extract_features]
        ORCH --> M1[M1 : cause de lenteur]
        ORCH --> T7[list_index_candidates]
        ORCH --> M2[M2 : gain des index]
        ORCH --> T4[test_hypothetical_index]
        ORCH --> M3[M3 : temps estimé]
        ORCH --> TXT[Gabarits d'explication]
    end

    MOD -->|chargés au démarrage| AGENT
    API --> ORCH
    T1 -->|pg_stat_statements| DB[(PostgreSQL 16 - TPC-H)]
    T3 -->|EXPLAIN ANALYZE| DB
    T7 -->|pg_stats, information_schema| DB
    T4 -->|HypoPG| DB
    GEN --> DB
    HYP1 --> DB
    ORCH -->|cause, index, gain, temps| API
    API -->|JSON| UI
```

Parcours d'une requête (F1 puis F2) : l'utilisateur clique sur « Analyser » → Streamlit appelle `POST /recommend/{queryid}` → l'orchestrateur appelle `run_explain` puis `extract_features` → M1 prédit la cause (par exemple « index manquant », confiance 0,91) → comme la cause relève d'un index, `list_index_candidates` extrait les colonnes candidates avec sqlglot et lit leurs statistiques → M2 prédit le gain de chaque candidat → `test_hypothetical_index` vérifie les 3 meilleurs avec HypoPG → seuls ceux qui dépassent 20 % de gain sont gardés → les gabarits rédigent l'explication → l'API renvoie cause, explication, index et gains → l'interface les affiche.

**3.2 Légende du schéma**
- Générateur de requêtes défectueuses : produit les plans étiquetés du jeu D1 (F1, F3).
- Mesure des gains HypoPG : produit le jeu D2 (F2).
- Extraction des caractéristiques : transforme un plan JSON en environ 25 valeurs chiffrées ; même code à l'entraînement et en production (F1, F2, F3).
- Entraînement et évaluation : scripts `train_m1.py`, `train_m2.py`, `train_m3.py`, validation croisée par gabarit, métriques en JSON (F1, F2, F3).
- Modèles M1, M2, M3 : fichiers `.joblib` chargés par l'API au démarrage (F1, F2, F3).
- Interface Streamlit : les trois écrans (F1, F2, F3).
- API FastAPI : point d'entrée unique, valide les entrées (F1, F2, F3).
- Orchestrateur LangGraph : enchaîne les étapes et choisit la branche selon la cause prédite (F1, F2, F3).
- `get_slow_queries` : classement des requêtes dans `pg_stat_statements` (F1).
- `run_explain` : `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` dans une transaction annulée, ou `EXPLAIN` seul pour F3 (F1, F2, F3).
- `extract_features` : appelle l'extraction des caractéristiques (F1, F2, F3).
- M1 : classifieur de la cause de lenteur, 6 classes (F1).
- `list_index_candidates` : colonnes candidates (sqlglot) et leurs statistiques `pg_stats` (F2).
- M2 : régression du gain de chaque index candidat (F2).
- `test_hypothetical_index` : vérification du gain par index hypothétique HypoPG (F2).
- M3 : régression du temps d'exécution à partir du plan estimé (F3).
- Gabarits d'explication : texte français rempli avec la prédiction et les chiffres du plan (F1, F2).
- PostgreSQL 16 avec base TPC-H et HypoPG : base analysée et source des données d'entraînement (F1, F2, F3).

**3.3 Maquette des écrans**

| Écran | Image (`img/...`) | Fonctionnalités affichées | Action principale de l'utilisateur |
| :---- | :---- | :---- | :---- |
| E1 – Tableau des requêtes lentes | `img/e1-requetes-lentes.png` | F1 | Trier le tableau et cliquer sur « Analyser » pour une requête |
| E2 – Diagnostic et recommandation | `img/e2-diagnostic.png` | F1, F2 | Lire la cause prédite, comparer les index candidats, copier le script `CREATE INDEX` |
| E3 – Estimation avant exécution | `img/e3-estimation.png` | F3, F1 | Coller une requête et lancer l'estimation |

Contenu des écrans (à reproduire dans les images, dessinées à la main ou sur Excalidraw) :

- **E1** : en haut, état de la connexion (« Connecté à tpch – lecture seule ») et bouton « Rafraîchir ». Au centre, tableau : rang, début de la requête SQL, nombre d'appels, temps moyen (ms), part du temps total (barre), **cause prédite** (étiquette colorée) avec sa confiance. Un bouton « Analyser » par ligne. Menu latéral : E1, E3, et une page « Modèles » qui affiche les métriques d'entraînement.
- **E2** : à gauche, la requête SQL complète et le plan en arbre, nœud le plus coûteux en rouge. À droite, encadré « Cause prédite : index manquant (91 %) » avec les 3 caractéristiques décisives (par exemple « 6 M lignes lues par balayage séquentiel », « 98 % des lignes rejetées par le filtre ») et l'explication en français. Dessous, tableau des index candidats : instruction `CREATE INDEX`, gain prédit par M2, gain vérifié HypoPG, coût avant / après. Bouton « Copier le script » et avertissement « À appliquer par un humain, de préférence avec `CREATE INDEX CONCURRENTLY` ».
- **E3** : zone de saisie de la requête SQL, bouton « Estimer ». Dessous : temps estimé par M3 (par exemple « environ 4,2 s, fourchette 2 à 8 s »), cause de risque prédite par M1 si la requête risque d'être lente, et rappel que la requête n'a pas été exécutée.

**3.4 Parcours utilisateur**
E1 (la requête Q18 est en tête avec 38 % du temps total, cause prédite « index manquant ») → clic « Analyser » → E2 (balayage séquentiel de `lineitem` ; M2 classe `lineitem(l_orderkey)` en premier, gain vérifié 85 %) → clic « Copier le script » → retour E1 via le menu.
Parcours secondaire : menu → E3 → collage d'une nouvelle requête → « Estimer » → temps estimé et alerte affichés.

**Critères d'acceptation (vérifiés par le relecteur)**

- [ ] Chaque composant du livrable 1 apparaît dans le schéma, et inversement.
- [ ] Le parcours d'une requête se suit de bout en bout sur le schéma.
- [ ] Chaque fonctionnalité du MVP est visible sur au moins un écran.
- [ ] Le schéma s'affiche correctement sur GitHub (Mermaid valide ou image présente).
- [ ] Pour une équipe de 4 : les agents ou sous-systèmes et leurs échanges sont représentés (sans objet pour un binôme).

---

## Livrable 4 : pipeline des tâches prévues

Consolidateur : Wissal Faquih   Relecteur : Amine Bouifalane   Fichier : `docs/semaine1/4-pipeline.md`

Chaque tâche est aussi une issue GitHub (étiquettes `F1`, `F2`, `F3`, `données`, `modèle`, `infra`, `semaine-N`) dans le tableau GitHub Projects du dépôt.

**4.1 Liste des tâches**

| ID | Tâche | Fonctionnalité | Responsable | Dépend de | Semaine | Durée | Terminée quand ? (critère vérifiable) |
| :---- | :---- | :---- | :---- | :---- | :---- | :---- | :---- |
| T1 | Image PostgreSQL 16 avec HypoPG (Dockerfile), script d'initialisation (extensions `pg_stat_statements` et `hypopg`, rôle `readonly_user`), `docker-compose` sans Ollama | Infra | Amine | – | 1 | 1 j | `docker compose up db` démarre ; `CREATE EXTENSION hypopg` et `SELECT * FROM pg_stat_statements` réussissent ; `readonly_user` ne peut pas créer de table. |
| T2 | Générer TPC-H aux facteurs 0,1 et 1, charger les deux bases, produire `data/sample/` réel | F1, F2, F3 | Wissal | T1 | 1 | 1 j | `SELECT count(*) FROM lineitem` renvoie environ 600 000 et 6 millions ; `data/sample/` contient les fichiers listés en 2.1. |
| T3 | Script de charge (22 requêtes + `orders_skew`), export réel `pg_stat_statements` et 3 plans JSON | F1 | Wissal | T2 | 1 | 1 j | `scripts/run_workload.py` remplit `pg_stat_statements` ; les 3 plans sont dans `data/sample/plans/`. |
| T4 | Prototype en script : top 5 des requêtes lentes, `EXPLAIN` JSON, première extraction de caractéristiques et diagnostic par règles (référence de comparaison) | F1 | Amine | T2 | 1 | 1 j | `python prototype.py` affiche, pour 3 requêtes, les caractéristiques extraites et une cause trouvée par règles. |
| T5 | Générateur de requêtes défectueuses : 30 gabarits × 6 classes, exécution et sauvegarde des plans (jeu D1 brut) | F1, F3 | Wissal | T3 | 2 | 2 j | Au moins 3 000 plans JSON avec étiquette et temps, environ 500 par classe. |
| T6 | `features.py` : extraction d'environ 25 caractéristiques depuis un plan JSON, tests unitaires | F1, F2, F3 | Amine | T4 | 2 | 2 j | `pytest tests/test_features.py` passe ; `plans_features.csv` (D1) est produit sans valeur manquante. |
| T7 | Entraînement de M1 : Random Forest puis LightGBM, validation croisée par gabarit, comparaison avec les règles de T4 | F1 | Amine | T5, T6 | 2 | 1 j | `models/m1.joblib` et `results/m1_metrics.json` produits ; F1-score macro ≥ 0,85 sur les gabarits mis de côté. |
| T8 | Jeu D2 : génération des index candidats et mesure des gains avec HypoPG, confirmation réelle sur 50 cas | F2 | Wissal | T5 | 2 | 2 j | `index_gains.csv` contient au moins 3 000 paires ; écart médian HypoPG / réel documenté. |
| T9 | Entraînement de M2 (régression LightGBM du gain) | F2 | Amine | T8 | 2 | 1 j | `models/m2.joblib` produit ; meilleur index retrouvé dans ≥ 70 % des cas de test. |
| T10 | Agent LangGraph : graphe d'états, outils, chargement de M1 et M2, vérification HypoPG, gabarits d'explication | F1, F2 | Amine | T7, T9 | 3 | 2 j | Pour Q18, l'agent renvoie cause, explication et index vérifié ; aucun index réel créé. |
| T11 | API FastAPI : `/slow-queries`, `/analyze/{queryid}`, `/recommend/{queryid}`, `/estimate`, chargement des modèles au démarrage | F1, F2, F3 | Wissal | T7 | 3 | 1 j | Les 4 routes répondent dans `/docs` ; `pytest tests/api` passe. |
| T12 | Interface Streamlit : écrans E1, E2, E3 et page « Modèles » | F1, F2, F3 | Amine | T10, T11 | 3 | 2 j | Le parcours du livrable 3.4 se déroule de bout en bout sur l'interface. |
| T13 | Dockerfiles API et UI, `docker-compose` complet, GitHub Actions (ruff, pytest avec service PostgreSQL, test de non-régression de M1) | Infra | Wissal | T11 | 3 | 1 j | `docker compose up` lance les 3 services ; la CI est au vert sur `main`. |
| T14 | Jeu de test de l'agent (24 cas) et script d'évaluation des indicateurs | F1, F2, F3 | Wissal | T10 | 3 | 2 j | `python eval.py` produit `results/metrics.json` avec les indicateurs de la section 2.5. |
| T15 | Entraînement de M3 (régression du temps d'exécution) et branchement sur `/estimate` | F3 | Wissal | T6, T11 | 4 | 1 j | `models/m3.joblib` produit ; R² ≥ 0,7 sur le logarithme du temps ; E3 affiche l'estimation. |
| T16 | Mesure réelle du gain des index proposés sur les 12 cas lents et analyse des erreurs de M1 (matrice de confusion, importance des caractéristiques) | F1, F2 | Amine | T14 | 4 | 1 j | Tableau des gains réels et matrice de confusion dans `results/`. |
| T17 | Démonstration et support de soutenance | – | Amine | T16 | 4 | 1 j | Diaporama prêt et démo répétée une fois en moins de 10 min. |
| T18 | README, fiche de chaque modèle (données, métriques, limites), rapport final, gel du code (étiquette `v1.0`) | – | Wissal | T14, T15 | 4 | 1 j | README avec installation en 3 commandes ; fiches des modèles dans `docs/models/` ; étiquette `v1.0` posée. |

**4.2 Jalons hebdomadaires**

| Semaine | Jalon démontrable | Tâches qui y mènent |
| :---- | :---- | :---- |
| 1 | Dossier de lancement fusionné, base chargée, prototype en script | T1, T2, T3, T4 |
| 2 | Données d'entraînement générées, modèles M1 et M2 entraînés et évalués | T5, T6, T7, T8, T9 |
| 3 | MVP complet (F1, F2) exposé par l'API et l'interface, Docker et CI au vert | T10, T11, T12, T13, T14 |
| 4 | F3 ajoutée, résultats mesurés, code gelé, soutenance | T15, T16, T17, T18 |

**4.3 Chemin critique et charge**

- Chaîne de tâches dont le moindre retard décale la soutenance : T1 → T2 → T3 → T5 → T8 → T9 → T10 → T12, puis T14 → T16 → T17. Le point le plus risqué est la génération des données (T5, T8) : si elle prend du retard, on réduit à 4 classes et 1 500 plans, et on entraîne d'abord sur le facteur 0,1 seulement.
- Charge par membre : Amine 12 jours (T1, T4, T6, T7, T9, T10, T12, T16, T17) ; Wissal 12 jours (T2, T3, T5, T8, T11, T13, T14, T15, T18). Écart : 0 jour.

**Critères d'acceptation (vérifiés par le relecteur)**

- [ ] Aucune tâche ne dépasse 2 jours.
- [ ] Chaque fonctionnalité du MVP a au moins une tâche, et chaque tâche a un critère de fin vérifiable.
- [ ] Le MVP est complet au plus tard en fin de semaine 3.
- [ ] Chaque membre a saisi ses propres tâches ; l'écart de charge entre membres reste inférieur à 2 jours.
- [ ] Les tâches existent comme issues GitHub.

---

## Remise et décision de l'enseignant

**Checklist de remise (coordinatrice : Wissal Faquih)**

- [ ] `docs/semaine1/README.md` avec la répartition rédacteurs et relecteurs
- [ ] Les quatre livrables fusionnés sur la branche principale, chacun par une pull request approuvée par son relecteur
- [ ] Échantillon de données dans `data/sample/`
- [ ] Schéma et écrans visibles sur GitHub
- [ ] Issues GitHub créées pour les tâches du pipeline
- [ ] Étiquette `semaine1-remis` posée et enseignant prévenu

**Décision de l'enseignant (sous 48 heures)**

| Critère | Type | Respecté | Commentaire |
| :---- | :---- | :---- | :---- |
| Données accessibles et échantillon présent (L2) | Bloquant | ☐ |  |
| MVP réaliste en 4 semaines pour cette taille d'équipe (L1, L4) | Bloquant | ☐ |  |
| Livrables répartis, chacun avec un rédacteur et un relecteur distincts | Bloquant | ☐ |  |
| Licence et données personnelles traitées (L2) | Bloquant | ☐ |  |
| Architecture cohérente avec les fonctionnalités (L1, L3) | À améliorer | ☐ |  |
| Écrans couvrant tout le MVP (L3) | À améliorer | ☐ |  |
| Tâches courtes, critères de fin vérifiables, charge équilibrée (L4) | À améliorer | ☐ |  |
| Alternative de repli et jeu de test définis (L2) | À améliorer | ☐ |  |

**Décision** : ☐ Validé   ☐ À reprendre   ☐ Refusé (changement de sujet)

Date et visa : \_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_\_
