# Livrable 3 : maquette globale

**Projet n° 11 : Agent de gestion de base de données**
Rédacteur : Amine Bouifalane (`@aminebouifalane`) · Relectrice : Wissal Faquih (`@wissalfaquih-dotcom`)
Version 2 · 23 novembre 2026 · Référence : [livrable 1, tableau 1.5](1-descriptif.md#15-services-et-composants-techniques)

> Ce document remplace `docs/architecture.md` (version 1, qui reposait sur un LLM). Le projet n'utilise aucun modèle de langage : les décisions de l'agent viennent de nos modèles M1, M1-est, M2 et M3, et les explications de gabarits de texte.
>
> Les chiffres affichés dans les écrans et les parcours (temps, confiances, gains) sont **illustratifs**. Ils seront remplacés par les valeurs mesurées une fois la base chargée et les modèles entraînés.

---

## 3.1 Schéma d'architecture

Le schéma est présenté en deux vues pour rester lisible sur GitHub. Les nœuds présents dans les deux vues (`features.py`, PostgreSQL 16, fichiers des modèles, `queries.jsonl`) sont les mêmes composants.

### Vue A : exécution de l'agent (Docker Compose)

```mermaid
flowchart TB
    user(["Utilisateur<br/>développeur back-end ou DBA junior"])

    subgraph compose["Docker Compose"]
        ui["Interface Streamlit (service ui)<br/>E1 · E2 · E3 · page Modèles"]
        api["API FastAPI (service api)<br/>/slow-queries · /analyze/{queryid}<br/>/recommend/{queryid} · /estimate"]

        subgraph agent["Agent LangGraph : graphe d'états, sans LLM"]
            orch["Orchestrateur"]

            subgraph tools["Outils, lecture seule"]
                direction LR
                toolslow["get_slow_queries"]
                toolschema["get_schema"]
                toolexplain["run_explain"]
                toolfeat["extract_features"]
                toolcand["list_index_candidates<br/>sqlglot"]
                toolhypo["test_hypothetical_index"]
            end

            subgraph models["Modèles chargés au démarrage"]
                direction LR
                m1["M1 : cause de lenteur<br/>6 classes, RF puis LightGBM"]
                m1est["M1-est : cause sans exécution<br/>caractéristiques est_* seules"]
                m2["M2 : gain d'un index<br/>régression LightGBM"]
                m3["M3 : log du temps<br/>régression LightGBM"]
            end

            templates["Gabarits d'explication<br/>texte français déterministe"]
        end

        subgraph dbsvc["Service db : image agentdb/postgres-hypopg:16"]
            ro{{"Rôle readonly_user<br/>lecture seule, aucun droit CREATE"}}
            pg[("PostgreSQL 16<br/>pg_stat_statements + HypoPG<br/>tpch (SF1) · tpch_sf01 (SF0,1)")]
        end
    end

    featurelib["Extraction des caractéristiques<br/>features.py : est_* et act_*"]
    queriesfile[("data/workload/queries.jsonl")]
    modelfiles[("models/*.joblib")]
    ci["GitHub Actions<br/>ruff · pytest sur l'image db/ (REQUIRE_DB=1)<br/>non-régression de M1"]

    user --> ui
    ui -->|"HTTP, JSON"| api
    api --> orch
    orch -->|"appelle"| tools
    orch -->|"prédit avec"| models
    orch -->|"rédige avec"| templates

    queriesfile -->|"exemplaire exécutable"| toolexplain
    toolfeat -->|"appelle"| featurelib
    modelfiles -->|"chargés au démarrage"| models

    toolslow -->|"pg_stat_statements"| ro
    toolschema -->|"information_schema"| ro
    toolexplain -->|"EXPLAIN ANALYZE, BUFFERS, JSON<br/>ou EXPLAIN seul"| ro
    toolcand -->|"pg_stats"| ro
    toolhypo -->|"HypoPG puis hypopg_reset"| ro
    ro -->|"DB_URL"| pg

    ci -.->|"construit et teste"| dbsvc
    ci -.->|"F1 macro minimal"| m1
```

### Vue B : pipeline d'entraînement (hors ligne)

Les scripts du pipeline sont les seuls à se connecter avec `DB_ADMIN_URL` (rôle `postgres`) : ils exécutent la charge et les gabarits défectueux, et modifient volontairement la base de travail (index supprimés, `work_mem` réduit, statistiques faussées).

```mermaid
flowchart LR
    pg[("PostgreSQL 16<br/>tpch · tpch_sf01")]

    workload["Script de charge<br/>22 requêtes TPC-H + orders_skew"]
    generator["Générateur D1<br/>30 gabarits × défauts introduits"]
    gainlab["Mesure des gains D2<br/>index hypothétiques HypoPG"]
    featurelib["Extraction des caractéristiques<br/>features.py"]
    trainers["Entraînement et évaluation<br/>train_m1.py · train_m2.py · train_m3.py<br/>GroupKFold par gabarit, graine fixe"]

    queriesfile[("data/workload/queries.jsonl")]
    d1data[("Jeu D1<br/>plans étiquetés, 6 classes")]
    d2data[("Jeu D2<br/>paires requête / index + gain")]
    modelfiles[("models/*.joblib<br/>results/*_metrics.json")]

    pg -->|"pg_stat_statements"| workload
    pg -->|"plans EXPLAIN ANALYZE JSON"| generator
    pg -->|"coûts avant / après HypoPG"| gainlab
    workload --> queriesfile
    generator --> featurelib
    featurelib --> d1data
    gainlab --> d2data
    d1data --> trainers
    d2data --> trainers
    trainers --> modelfiles
```

**Parcours d'une requête (F1 puis F2), à suivre sur le schéma**

1. Dans E1, l'utilisateur clique sur « Analyser » : **Interface Streamlit** appelle la route `/recommend/{queryid}` de l'**API FastAPI**, qui valide l'identifiant et passe la main à l'**Orchestrateur**.
2. `run_explain` lit dans `data/workload/queries.jsonl` l'exemplaire exécutable de la requête (le texte de `pg_stat_statements` contient des `$1`), puis exécute `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` via le rôle **readonly_user**, dans une transaction en lecture seule annulée à la fin. Sans exemplaire, il obtient le plan estimé par `EXPLAIN (GENERIC_PLAN)` et l'orchestrateur utilise M1-est au lieu de M1.
3. `extract_features` appelle **features.py** (le même code qu'à l'entraînement) : environ 25 valeurs, groupes `est_*` et `act_*`.
4. **M1** prédit la cause (par exemple « index manquant », confiance 0,91) et les 3 caractéristiques qui ont le plus pesé pour ce plan.
5. Si la cause relève d'un index (voir 3.5), `get_schema` et `list_index_candidates` extraient avec sqlglot les colonnes des `WHERE`, `JOIN` et `ORDER BY`, construisent les candidats simples et composés de 2 colonnes, et lisent leurs statistiques dans `pg_stats`.
6. **M2** prédit le gain de chaque candidat ; l'orchestrateur garde les 3 meilleurs.
7. `test_hypothetical_index` crée chacun des 3 en index hypothétique, relance `EXPLAIN` sans `ANALYZE`, calcule `(coût avant − coût après) / coût avant`, puis appelle `hypopg_reset()`. Seuls les index dont le gain vérifié dépasse 20 % sont proposés.
8. Les **Gabarits d'explication** rédigent le diagnostic en français avec la classe, la confiance et les chiffres du plan.
9. L'API renvoie en JSON la cause, l'explication, les candidats et leurs gains ; l'interface affiche E2.

**Parcours secondaire (F3).** Dans E3, l'utilisateur colle une requête → route `/estimate` → `run_explain` obtient le plan par `EXPLAIN` seul (la requête n'est jamais exécutée) → `extract_features` ne renvoie que le groupe `est_*` → **M3** estime le temps, **M1-est** signale la cause probable si la requête risque d'être lente → gabarits → E3.

---

## 3.2 Légende du schéma

| Nœud du schéma | Composant du tableau 1.5 (L1) | Rôle | Fonctionnalités |
| :-- | :-- | :-- | :-- |
| Interface Streamlit | Interface | Écrans E1, E2, E3 et page « Modèles » | F1, F2, F3 |
| API FastAPI | API | Point d'entrée unique, 4 routes, validation Pydantic | F1, F2, F3 |
| Orchestrateur (Agent LangGraph) | Orchestration de l'agent | Graphe d'états sans LLM, branche selon la cause prédite (3.5) | F1, F2, F3 |
| `get_slow_queries` | Outils appelés par l'agent | Top 10 de `pg_stat_statements` (temps total, moyen, appels, part) | F1 |
| `get_schema` | Outils appelés par l'agent | Tables, colonnes, index existants (`information_schema`, catalogue) | F2 |
| `run_explain` | Outils appelés par l'agent | `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` sur l'exemplaire, ou `EXPLAIN` seul / `GENERIC_PLAN` | F1, F2, F3 |
| `extract_features` | Outils appelés par l'agent | Appelle `features.py` sur le plan JSON | F1, F2, F3 |
| `list_index_candidates` | Outils appelés par l'agent | Colonnes candidates par sqlglot, statistiques `pg_stats` | F2 |
| `test_hypothetical_index` | Outils appelés par l'agent | Gain de coût estimé avec HypoPG, puis `hypopg_reset()` | F2 |
| M1 | Modèle M1 | Cause de lenteur parmi 6 classes, sur `est_*` et `act_*` | F1 |
| M1-est | Variante M1-est | Même classification sur `est_*` seules (requête non exécutée) | F1, F3 |
| M2 | Modèle M2 | Gain prédit de chaque index candidat | F2 |
| M3 | Modèle M3 | Logarithme du temps d'exécution à partir du plan estimé | F3 |
| Gabarits d'explication | Génération des explications | Texte français rempli avec la prédiction et les chiffres du plan | F1, F2, F3 |
| Extraction des caractéristiques (`features.py`) | Extraction des caractéristiques | Plan JSON → ~25 valeurs ; même code à l'entraînement et en production | F1, F2, F3 |
| Script de charge, Générateur D1, Mesure des gains D2, `train_m*.py` | Pipeline d'entraînement | Générer les données, entraîner, évaluer, sauvegarder | F1, F2, F3 |
| PostgreSQL 16 | Base de données | Bases `tpch` et `tpch_sf01`, `pg_stat_statements`, HypoPG | F1, F2, F3 |
| Rôle `readonly_user` | Rôle `readonly_user` | Seule identité de l'agent (`DB_URL`) ; ne peut rien créer ni modifier | F1, F2, F3 |
| Docker Compose (services ui, api, db) et GitHub Actions | Conteneurs et intégration continue | Lancement en une commande ; ruff, pytest, non-régression de M1 à chaque PR | – |

**Nœuds qui ne sont pas des composants.** « Utilisateur » est l'acteur. `queries.jsonl`, Jeu D1, Jeu D2 et `models/*.joblib` sont des fichiers produits par le pipeline d'entraînement (formes en cylindre), pas des services.

**Conventions.** Flèche pleine : appel ou flux de données. Flèche pointillée : vérification par la CI. Cylindre : base ou fichier de données. Hexagone : rôle de sécurité. Tout ce qui est dans la vue A passe par `readonly_user` (`DB_URL`) ; seuls les scripts de la vue B utilisent `DB_ADMIN_URL`.

**Contrôle « et inversement ».** Chaque ligne du tableau 1.5 a au moins un nœud ci-dessus, et chaque nœud du schéma est soit l'un de ces composants, soit l'acteur, soit un fichier produit.

---

## 3.3 Maquette des écrans

| Écran | Image | Fonctionnalités affichées | Action principale de l'utilisateur |
| :-- | :-- | :-- | :-- |
| E1 – Requêtes lentes | [`img/e1-requetes-lentes.png`](img/e1-requetes-lentes.png) | F1 | Trier le tableau, cliquer sur « Analyser » |
| E2 – Diagnostic et recommandation | [`img/e2-diagnostic.png`](img/e2-diagnostic.png) | F1, F2 | Lire la cause, comparer les index candidats, copier le script `CREATE INDEX` |
| E3 – Estimation avant exécution | [`img/e3-estimation.png`](img/e3-estimation.png) | F3 (M3), F1 (M1-est) | Coller une requête, cliquer sur « Estimer » |

Les sources des images sont dans `img/src/` (une page HTML par écran) ; voir `img/src/README.md` pour les régénérer.

### E1 – Requêtes lentes

![E1 – Requêtes lentes](img/e1-requetes-lentes.png)

- **Menu latéral** (commun aux écrans) : « Requêtes lentes » (E1), « Estimation » (E3), « Modèles ». E2 s'ouvre depuis E1 par « Analyser ». En bas du menu : base sélectionnée (`tpch` ou `tpch_sf01`).
- **Bandeau** : « Connecté à `tpch` – lecture seule (`readonly_user`) », date du dernier rafraîchissement, bouton « Rafraîchir ».
- **Tableau des 10 requêtes** (`/slow-queries`) : rang, début du texte SQL, nombre d'appels, temps moyen (ms), temps total (s), part du temps total (barre), **cause prédite** (étiquette colorée par classe) avec la confiance, bouton « Analyser ».
- La cause est calculée une fois par requête au rafraîchissement et gardée en cache par l'API ; pendant le calcul, l'étiquette affiche « analyse… ». Une requête sans exemplaire exécutable affiche la cause de M1-est avec la mention « estimée ».
- Tri par clic sur l'en-tête de colonne (par défaut : part du temps total décroissante).

### E2 – Diagnostic et recommandation

![E2 – Diagnostic et recommandation](img/e2-diagnostic.png)

- **Colonne gauche** : texte SQL complet de l'exemplaire analysé ; plan en arbre (type de nœud, relation, lignes estimées / réelles, coût) avec le nœud le plus coûteux en rouge ; temps d'exécution mesuré.
- **Colonne droite** : encadré « Cause prédite : index manquant (91 %) » ; les 3 caractéristiques qui ont le plus pesé pour ce plan, exprimées en clair avec leur valeur ; explication en français de 3 à 5 lignes produite par les gabarits.
- **Tableau des index candidats** : instruction `CREATE INDEX`, gain prédit par M2, gain vérifié HypoPG, coût estimé avant / après, statut (« Proposé » si le gain vérifié dépasse 20 %, sinon « Rejeté (< 20 %) »).
- Bouton « Copier le script » (seulement les index proposés) et avertissement : « À appliquer par un humain, de préférence avec `CREATE INDEX CONCURRENTLY`. Le gain affiché est un gain de coût estimé par l'optimiseur, pas un gain de temps garanti. »
- Si la cause ne relève pas d'un index (mauvaise estimation, fonction sur colonne, requête saine), le tableau des candidats est remplacé par la recommandation textuelle correspondante (3.5).

### E3 – Estimation avant exécution

![E3 – Estimation avant exécution](img/e3-estimation.png)

- Zone de saisie SQL, choix de la base, bouton « Estimer » (`/estimate`). Seule une instruction `SELECT` unique est acceptée (contrôle par sqlglot avant tout appel à la base).
- **Résultat** : temps estimé par M3 (par exemple « environ 4,2 s, fourchette 2 à 8 s ») ; si la requête risque d'être lente, alerte avec la cause probable prédite par M1-est et sa confiance ; résumé du plan estimé (coût total, lignes estimées, nœud le plus coûteux).
- Rappel permanent : « Requête non exécutée : plan obtenu par `EXPLAIN` sans `ANALYZE`. » et « Estimation valable pour la machine d'entraînement. »

### Page « Modèles »

Pas d'image dédiée : tableau des métriques lues dans `results/m*_metrics.json` (F1 macro de M1, M1-est et de la méthode à règles ; taux de meilleur index retrouvé et Spearman de M2 ; R² et erreur relative médiane de M3), date d'entraînement et nombre d'exemples.

---

## 3.4 Parcours utilisateur

**Parcours principal (F1 puis F2).** E1 : la requête Q18 est en tête avec 38 % du temps total, cause prédite « index manquant » (91 %) → clic « Analyser » → E2 : balayage séquentiel de `lineitem` en rouge dans le plan ; la clé primaire `(l_orderkey, l_linenumber)` indexe déjà `l_orderkey`, mais pas `l_quantity` que la sous-requête additionne ; M2 classe `lineitem (l_orderkey, l_quantity)` en premier ; gain vérifié par HypoPG 43,9 % (coût estimé 672 564 → 377 519) → clic « Copier le script » → retour à E1 par le menu.

> Les gains vérifiés par HypoPG et les coûts de l'écran E2 sont **mesurés** sur notre base SF 1 (1er décembre 2026) ; les autres valeurs restent illustratives. Un index sur `l_orderkey` seul ne ferait que doubler la tête de la clé primaire (gain mesuré limité à 24 %) : il n'est pas retenu comme exemple. Les cas d'école de l'index manquant sont Q17 et Q20 (gain HypoPG de 90 % à 100 % avec `lineitem (l_partkey)` ou `lineitem (l_partkey, l_suppkey)`) ; elles dépassent 180 s à SF 1 et serviront au jeu de test de l'agent (T14).

**Parcours secondaire (F3).** Menu → « Estimation » (E3) → collage d'une nouvelle requête → « Estimer » → temps estimé, fourchette et alerte de risque affichés, sans exécution.

---

## 3.5 Graphe d'états de l'agent

Les branches dépendent de la classe prédite. Seules les causes qu'un index peut corriger déclenchent la recherche de candidats.

```mermaid
flowchart LR
    start(["Requête choisie"]) --> plan["Obtenir le plan<br/>run_explain"]
    plan --> feats["Caractéristiques<br/>extract_features"]
    feats --> diag{"Cause prédite<br/>M1 ou M1-est"}
    diag -->|"index manquant<br/>tri sur disque<br/>jointure inadaptée"| cand["Candidats<br/>get_schema, list_index_candidates"]
    cand --> rank["Gain prédit<br/>M2, 3 meilleurs"]
    rank --> verify["Vérification<br/>test_hypothetical_index"]
    verify --> keep{"Gain vérifié<br/>supérieur à 20 % ?"}
    keep -->|"oui"| report["Rapport<br/>gabarits d'explication"]
    keep -->|"non"| advice
    diag -->|"mauvaise estimation<br/>fonction sur colonne<br/>requête saine"| advice["Recommandation textuelle<br/>ANALYZE, réécriture, rien à faire"]
    advice --> report
    report --> done(["Réponse JSON à l'API"])
```

La recommandation textuelle n'est qu'un conseil : l'agent ne lance ni `ANALYZE` ni réécriture (hors périmètre, livrable 1, section 1.6).

---

**Critères d'acceptation (vérifiés par la relectrice)**

- [ ] Chaque composant du livrable 1 apparaît dans le schéma, et inversement (tableau 3.2).
- [ ] Le parcours d'une requête se suit de bout en bout sur le schéma (3.1).
- [ ] Chaque fonctionnalité du MVP est visible sur au moins un écran (F1 : E1, E2 ; F2 : E2 ; F3 : E3).
- [ ] Le schéma s'affiche correctement sur GitHub (Mermaid valide) et les 3 images sont présentes.
- [ ] Pour une équipe de 4 : sous-systèmes et échanges représentés (sans objet pour un binôme).
