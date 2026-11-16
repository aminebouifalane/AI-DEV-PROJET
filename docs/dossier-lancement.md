# Dossier de lancement (semaine 1) — Projet n° 11 : Agent de gestion de base de données

Nov 9, 2026 · Binôme : Amine Bouifalane, Wissal Faquih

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
Dans une équipe de développement, les lenteurs d'une application viennent souvent de quelques requêtes SQL mal écrites ou privées d'index. Aujourd'hui, le développeur ou le DBA doit repérer ces requêtes à la main dans `pg_stat_statements` ou le journal des requêtes lentes, lancer `EXPLAIN ANALYZE`, lire un plan d'exécution parfois long de plusieurs centaines de lignes, puis deviner quel index créer et le tester. Ce travail demande une expertise que peu de développeurs ont, et il est rarement fait avant qu'un incident se produise.

**1.2 Objectif** : un agent qui repère automatiquement les requêtes SQL les plus coûteuses d'une base PostgreSQL, explique en français la cause de leur lenteur et propose un index dont le gain est vérifié avant toute modification de la base.

**1.3 Utilisateurs cibles et scénario d'usage principal**
Utilisateurs : développeurs back-end et DBA juniors qui maintiennent une base PostgreSQL.
Scénario principal :
1. L'utilisateur ouvre l'interface et connecte l'agent à la base (connexion en lecture seule).
2. L'agent affiche le classement des 10 requêtes les plus coûteuses (temps total, temps moyen, nombre d'appels).
3. L'utilisateur clique sur une requête : l'agent exécute `EXPLAIN (ANALYZE, BUFFERS)`, identifie le nœud le plus coûteux du plan (balayage séquentiel, tri sur disque, jointure en boucles imbriquées…) et rédige un diagnostic en français.
4. L'agent propose un ou plusieurs `CREATE INDEX`, les teste sous forme d'index hypothétiques (extension HypoPG, aucune écriture réelle) et affiche le coût estimé avant / après.
5. L'utilisateur copie le script SQL proposé ; il reste seul à décider de l'appliquer.
Scénario secondaire : l'utilisateur pose une question métier (« chiffre d'affaires par pays en 1995 ») et l'agent génère puis exécute une requête `SELECT` en lecture seule.

**1.4 Fonctionnalités du MVP** (binôme : 3 fonctionnalités)

| N° | Fonctionnalité | Ce que l'utilisateur voit ou obtient | Priorité |
| :---- | :---- | :---- | :---- |
| F1 | Détection et diagnostic des requêtes lentes | Un tableau des 10 requêtes les plus coûteuses tiré de `pg_stat_statements` ; pour chacune, le plan EXPLAIN mis en forme, le nœud le plus coûteux surligné et une explication en français de la cause (3 à 5 lignes). | Indispensable |
| F2 | Recommandation d'index vérifiée | Un ou plusieurs `CREATE INDEX` proposés, avec le coût estimé du plan avant / après (HypoPG) et le pourcentage de gain ; un index n'est proposé que si le gain estimé dépasse 20 %. | Indispensable |
| F3 | Génération de requêtes SQL à partir d'une question en langage naturel | La requête `SELECT` générée, son explication et les 50 premières lignes du résultat, exécutée avec un rôle en lecture seule. | Souhaitable |

**1.5 Services et composants techniques**

| Service ou composant | Rôle dans le projet | Technologie choisie | Pourquoi ce choix |
| :---- | :---- | :---- | :---- |
| Modèle (LLM ou ML) | Lire les plans, rédiger le diagnostic, choisir les colonnes à indexer, générer le SQL | Qwen2.5-Coder 7B, modèle ouvert exécuté en local avec Ollama (repli : `qwen2.5-coder:3b` si la machine est trop lente, ou une API gratuite proposant un modèle ouvert) | Gratuit, spécialisé en code et en SQL, gère l'appel d'outils ; aucune donnée de la base ne sort de la machine et aucun quota d'API ne bloque le projet. |
| Recherche ou mémoire (RAG, base vectorielle, SGBD) | Base analysée + connaissance du schéma fournie au LLM | PostgreSQL 16 avec `pg_stat_statements` et HypoPG ; schéma lu dans `information_schema` / `pg_catalog` | Le schéma tient dans le contexte du LLM : une base vectorielle n'apporte rien ici. HypoPG permet de tester un index sans le créer. |
| Outils appelés par l'agent | Actions concrètes sur la base | `get_slow_queries`, `get_schema`, `run_explain`, `test_hypothetical_index`, `run_readonly_query` (Python, psycopg 3) | Chaque outil fait une seule chose et est testable isolément ; l'agent n'a aucun outil capable de modifier la structure. |
| Orchestration de l'agent | Enchaîner les appels d'outils et le raisonnement | LangGraph | Graphe explicite (diagnostic → proposition → vérification) plus facile à déboguer et à tester qu'une boucle libre. |
| API | Exposer l'agent | FastAPI (`/slow-queries`, `/analyze/{id}`, `/recommend/{id}`, `/ask-sql`) | Imposé par le cadrage ; validation des entrées avec Pydantic et documentation OpenAPI automatique. |
| Interface | Écrans pour l'utilisateur | Streamlit | Interface en Python pur, rapide à construire pour un binôme en 4 semaines. |
| Conteneur et intégration continue | Déploiement et tests | Docker, Docker Compose (postgres + ollama + api + ui), GitHub Actions | Imposé par le cadrage ; la CI lance ruff et pytest contre un service PostgreSQL, avec un faux LLM aux réponses fixes (le vrai modèle est trop lourd pour la CI). |

**1.6 Hors périmètre**
- Application automatique d'un index ou de toute modification de structure (`CREATE`, `ALTER`, `DROP`) : l'agent propose, l'humain applique.
- SGBD autres que PostgreSQL (MySQL, Oracle, SQL Server).
- Réglage des paramètres du serveur (`work_mem`, `shared_buffers`…), partitionnement, réplication.
- Surveillance continue en production et alertes.
- Gestion des utilisateurs et authentification de l'interface.

**1.7 Écart avec la fiche du catalogue**
La fiche liste cinq fonctions ; nous les regroupons en trois fonctionnalités démontrables : « analyse les requêtes », « détecte les requêtes lentes » et « explique les problèmes de performance » forment F1 ; « propose des index » devient F2, avec un ajout : la vérification du gain par index hypothétiques (HypoPG) avant toute proposition, qui répond au point clé « prudence avant toute modification de structure ». « Génère des requêtes SQL » devient F3, limitée aux `SELECT` en lecture seule. Nous restreignons le projet à PostgreSQL pour tenir en 4 semaines.

**Critères d'acceptation (vérifiés par le relecteur)**

- [ ] Le problème et l'utilisateur sont compréhensibles sans le catalogue.
- [ ] Le nombre de fonctionnalités correspond à la taille de l'équipe.
- [ ] Chaque fonctionnalité est démontrable (pas de formulation vague comme « améliorer »).
- [ ] Chaque composant technique a une justification d'une ligne.
- [ ] Le hors périmètre est rempli.

---

## Livrable 2 : dataset

Rédacteur : Wissal Faquih   Relecteur : Amine Bouifalane   Fichiers : `docs/semaine1/2-dataset.md` \+ `data/sample/`

L'agent a besoin de trois types de données : une base avec un schéma réaliste, une charge de requêtes qui produit des requêtes lentes, et les plans d'exécution correspondants. Nous utilisons la base de référence TPC-H, conçue pour évaluer les performances des SGBD, et sa liste de 22 requêtes analytiques.

**2.1 Description**

| Rubrique | Réponse |
| :---- | :---- |
| Nom et source (lien) | Base dérivée de TPC-H, générée avec `dbgen` : spécification sur https://www.tpc.org/tpch/ ; outil `dbgen` : https://github.com/electrum/tpch-dbgen |
| Producteur ou propriétaire | Transaction Processing Performance Council (TPC) ; données générées par nos soins avec leur outil |
| Volume (nombre de fichiers, lignes, pages, taille) | Facteur d'échelle 1 : 8 tables, environ 8,6 millions de lignes (dont 6 millions dans `lineitem`), environ 1 Go en CSV, 1,5 Go une fois chargé dans PostgreSQL avec index. 22 requêtes de référence. |
| Format et structure (PDF, CSV, JSON, logs, images ; colonnes principales) | CSV délimités par `|` (une table par fichier) ; tables `region`, `nation`, `customer`, `supplier`, `part`, `partsupp`, `orders`, `lineitem` ; colonnes principales : clés (`o_orderkey`, `l_partkey`…), dates (`o_orderdate`, `l_shipdate`), montants (`l_extendedprice`, `l_discount`). Statistiques de requêtes : export CSV de `pg_stat_statements` (`queryid`, `query`, `calls`, `total_exec_time`, `mean_exec_time`, `rows`, `shared_blks_read`). Plans : JSON produit par `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`. |
| Langue et période couverte | Noms de colonnes et requêtes en anglais ; données synthétiques datées de 1992 à 1998 |
| Licence et droits d'usage | Outils distribués gratuitement par le TPC sous leur licence (EULA) : usage libre en enseignement et en recherche. Seule restriction : ne pas publier nos mesures sous le nom « résultats TPC-H » (réservé aux résultats audités) ; nous parlerons de « base dérivée de TPC-H ». |
| Données personnelles ou sensibles, et traitement prévu | Aucune : noms de clients et adresses générés aléatoirement (`Customer#000000001`…). |
| Emplacement des données complètes | Non versionnées : régénérées à l'identique par `scripts/generate_tpch.sh` (dbgen, facteur 1, graine fixe) puis chargées par `scripts/load_tpch.sql` au démarrage du conteneur PostgreSQL. Volume Docker `pgdata`. |

**Contenu de `data/sample/`** (moins de 2 Mo au total, produit par `scripts/make_sample.sh`) :
- `schema.sql` : schéma complet des 8 tables (clés primaires, sans index secondaires) ;
- `tables/<table>_100.csv` : 100 premières lignes de chaque table (8 fichiers) ;
- `queries/q01.sql` à `q22.sql` : les 22 requêtes de référence avec paramètres fixés ;
- `pg_stat_statements_sample.csv` : export d'environ 100 lignes après une exécution de la charge ;
- `plans/q03_explain.json`, `plans/q09_explain.json`, `plans/q18_explain.json` : trois plans d'exécution réels.

**2.2 Qualité constatée sur l'échantillon**
- Aucune valeur manquante et aucun doublon : les données sont générées, toutes les contraintes de clés sont respectées.
- Distribution uniforme des valeurs : les données réelles ont des valeurs très fréquentes (asymétrie) qui piègent l'optimiseur ; TPC-H ne les reproduit pas. Pour tester ce cas, nous ajouterons une table `orders_skew` où 30 % des commandes appartiennent à 1 % des clients.
- Une base TPC-H fraîchement chargée n'a pas d'index sur les clés étrangères : c'est volontaire, cela crée les requêtes lentes que l'agent doit détecter (balayages séquentiels sur `lineitem`).
- Colonnes `*_comment` composées de texte aléatoire sans sens : inutiles pour F3, ignorées dans le schéma fourni au LLM.
- Les temps mesurés dépendent de la machine : nous comparons des coûts estimés et des rapports avant / après, jamais des temps absolus entre deux machines.

**2.3 Justification**

| Fonctionnalité | Données utilisées | En quoi elles suffisent |
| :---- | :---- | :---- |
| F1 | Export `pg_stat_statements` après exécution des 22 requêtes + plans `EXPLAIN ANALYZE` JSON | Sans index secondaires, plusieurs requêtes (Q3, Q9, Q18, Q21…) dépassent plusieurs secondes : il y a de vraies requêtes lentes à classer et à diagnostiquer. |
| F2 | Schéma `schema.sql` + plans + extension HypoPG sur la base chargée | Les index utiles sur `lineitem` et `orders` sont connus dans la littérature : on peut vérifier si l'agent les retrouve et mesurer le gain réel. |
| F3 | Schéma des 8 tables + 12 questions métier rédigées par l'équipe | Le schéma est compact (61 colonnes) et métier (clients, commandes, fournisseurs) : il se prête à des questions en langage naturel avec une réponse SQL unique et vérifiable. |

**2.4 Alternative de repli**
Base **Pagila** (portage PostgreSQL de la base exemple Sakila : location de DVD), https://github.com/devrimgunduz/pagila — 15 tables, environ 50 000 lignes, se charge en une commande `psql`. Nous y générerons des données supplémentaires avec `generate_series` pour obtenir des requêtes lentes.
Ce que nous perdons : pas de liste de requêtes de référence (il faut écrire nous-mêmes la charge), volume trop faible sans données ajoutées, donc des lenteurs plus artificielles.

**2.5 Jeu de test** : 24 cas, rédigés par l'équipe dans `tests/eval/cases.yaml`.
- **12 cas de performance (F1, F2)** : une requête lente + la cause attendue (par exemple « balayage séquentiel sur `lineitem` faute d'index sur `l_orderkey` ») + l'index attendu. Origine : requêtes TPC-H Q3, Q5, Q9, Q10, Q12, Q18, Q21 et 5 requêtes que nous écrivons pour des cas précis (tri sur disque, fonction appliquée sur une colonne indexée, `LIKE '%…'`, jointure sur types différents, requête sur `orders_skew`). Rédaction : Wissal ; vérification des index attendus par mesure réelle : Amine.
- **12 cas texte → SQL (F3)** : une question en français + la requête de référence + le résultat attendu. Rédaction : Amine ; relecture : Wissal.
- **Indicateurs** : taux de cause correctement identifiée (F1, objectif ≥ 75 %), taux d'index attendu retrouvé et gain réel mesuré après création (F2, objectif ≥ 70 % et gain médian ≥ 50 %), exactitude du résultat (F3, même ensemble de lignes que la référence, objectif ≥ 70 %), zéro requête de modification exécutée.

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
    U[Utilisateur] --> UI[Interface Streamlit]
    UI -->|requête HTTP| API[API FastAPI]

    subgraph AGENT[Agent LangGraph]
        ORCH[Orchestrateur] -->|API Ollama :11434| LLM[Qwen2.5-Coder 7B - Ollama]
        ORCH --> T1[get_slow_queries]
        ORCH --> T2[get_schema]
        ORCH --> T3[run_explain]
        ORCH --> T4[test_hypothetical_index]
        ORCH --> T5[run_readonly_query]
        GARDE[Garde-fou SQL : SELECT uniquement] --> T5
    end

    API --> ORCH
    T1 -->|pg_stat_statements| DB[(PostgreSQL 16 - base TPC-H)]
    T2 -->|information_schema| DB
    T3 -->|EXPLAIN ANALYZE| DB
    T4 -->|HypoPG| DB
    T5 -->|rôle lecture seule| DB
    CHARGE[Script de charge : 22 requêtes] --> DB
    ORCH -->|diagnostic, index, gain, SQL| API
    API -->|réponse JSON| UI
```

Parcours d'une requête (F2) : l'utilisateur clique sur « Analyser » → Streamlit appelle `POST /recommend/{queryid}` → l'orchestrateur appelle `run_explain` (plan réel) puis `get_schema` (tables concernées) → le LLM identifie le nœud coûteux et propose des index → `test_hypothetical_index` crée chaque index en mode hypothétique et relance `EXPLAIN` → l'orchestrateur ne garde que les index avec plus de 20 % de gain → le LLM rédige l'explication → l'API renvoie diagnostic, index et gains → l'interface les affiche.

**3.2 Légende du schéma**
- Interface Streamlit : les trois écrans (F1, F2, F3).
- API FastAPI : point d'entrée unique, valide les entrées (F1, F2, F3).
- Orchestrateur LangGraph : enchaîne les étapes et les appels d'outils (F1, F2, F3).
- Qwen2.5-Coder 7B servi par Ollama (conteneur local) : diagnostic en français, choix des index, génération SQL (F1, F2, F3).
- `get_slow_queries` : lit le classement des requêtes dans `pg_stat_statements` (F1).
- `get_schema` : tables, colonnes, index existants et statistiques de la base (F1, F2, F3).
- `run_explain` : exécute `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` dans une transaction annulée (F1, F2).
- `test_hypothetical_index` : crée un index hypothétique HypoPG et compare les coûts (F2).
- `run_readonly_query` : exécute un `SELECT` avec un rôle en lecture seule et un délai maximal de 10 s (F3).
- Garde-fou SQL : analyse la requête générée avec sqlglot et rejette tout ce qui n'est pas un `SELECT` (F3).
- PostgreSQL 16 avec base TPC-H : base analysée (F1, F2, F3).
- Script de charge : exécute les 22 requêtes pour remplir `pg_stat_statements` (F1).

**3.3 Maquette des écrans**

| Écran | Image (`img/...`) | Fonctionnalités affichées | Action principale de l'utilisateur |
| :---- | :---- | :---- | :---- |
| E1 – Tableau des requêtes lentes | `img/e1-requetes-lentes.png` | F1 | Trier le tableau et cliquer sur « Analyser » pour une requête |
| E2 – Détail et recommandation | `img/e2-detail-requete.png` | F1, F2 | Lire le diagnostic, comparer avant / après, copier le script `CREATE INDEX` |
| E3 – Assistant SQL | `img/e3-assistant-sql.png` | F3 | Saisir une question en français et lancer la génération |

Contenu des écrans (à reproduire dans les images, dessinées à la main ou sur Excalidraw) :

- **E1** : en haut, état de la connexion (« Connecté à tpch – lecture seule ») et bouton « Rafraîchir ». Au centre, tableau : rang, début de la requête SQL, nombre d'appels, temps moyen (ms), temps total, part du temps total (barre). Un bouton « Analyser » par ligne. Menu latéral : E1, E3.
- **E2** : à gauche, la requête SQL complète. À droite, le plan d'exécution en arbre, nœud le plus coûteux en rouge. Dessous, encadré « Diagnostic » (texte du LLM). Puis tableau des index proposés : instruction `CREATE INDEX`, coût estimé avant, après, gain en %. Bouton « Copier le script » et avertissement « À appliquer par un humain, de préférence avec `CREATE INDEX CONCURRENTLY` ».
- **E3** : zone de saisie de la question, bouton « Générer ». Dessous : requête SQL générée (éditable), explication en deux lignes, tableau des 50 premières lignes du résultat, temps d'exécution.

**3.4 Parcours utilisateur**
E1 (l'utilisateur voit la requête Q18 en tête, 38 % du temps total) → clic « Analyser » → E2 (diagnostic : balayage séquentiel de `lineitem` pour la jointure sur `l_orderkey` ; index proposé sur `lineitem(l_orderkey)`, gain estimé 85 %) → clic « Copier le script » → retour E1 via le menu.
Parcours secondaire : menu → E3 → question « Quels sont les 10 clients ayant le plus commandé en 1996 ? » → « Générer » → résultat affiché.

**Critères d'acceptation (vérifiés par le relecteur)**

- [ ] Chaque composant du livrable 1 apparaît dans le schéma, et inversement.
- [ ] Le parcours d'une requête se suit de bout en bout sur le schéma.
- [ ] Chaque fonctionnalité du MVP est visible sur au moins un écran.
- [ ] Le schéma s'affiche correctement sur GitHub (Mermaid valide ou image présente).
- [ ] Pour une équipe de 4 : les agents ou sous-systèmes et leurs échanges sont représentés (sans objet pour un binôme).

---

## Livrable 4 : pipeline des tâches prévues

Consolidateur : Wissal Faquih   Relecteur : Amine Bouifalane   Fichier : `docs/semaine1/4-pipeline.md`

Calendrier : semaine 1 du 9 au 13 novembre, semaine 2 du 16 au 20, semaine 3 du 23 au 27, semaine 4 du 30 novembre au 4 décembre. Chaque tâche est aussi une issue GitHub (étiquettes `F1`, `F2`, `F3`, `infra`, `semaine-N`) dans le tableau GitHub Projects du dépôt.

**4.1 Liste des tâches**

| ID | Tâche | Fonctionnalité | Responsable | Dépend de | Semaine | Durée | Terminée quand ? (critère vérifiable) |
| :---- | :---- | :---- | :---- | :---- | :---- | :---- | :---- |
| T1 | Dépôt, structure et `docker-compose` PostgreSQL 16 avec `pg_stat_statements` et HypoPG ; installation d'Ollama et de `qwen2.5-coder:7b` | Infra | Amine | – | 1 | 1 j | `docker compose up db` démarre, `SELECT * FROM pg_stat_statements` et `CREATE EXTENSION hypopg` réussissent, et `ollama run qwen2.5-coder:7b` répond à une question SQL. |
| T2 | Générer TPC-H facteur 1, charger la base, produire `data/sample/` | F1, F2, F3 | Wissal | T1 | 1 | 1 j | `SELECT count(*) FROM lineitem` renvoie environ 6 millions ; `data/sample/` est fusionné et fait moins de 10 Mo. |
| T3 | Script de charge (22 requêtes + `orders_skew`), export `pg_stat_statements` et plans JSON | F1 | Wissal | T2 | 1 | 1 j | `scripts/run_workload.py` remplit `pg_stat_statements` ; les 3 plans JSON sont dans `data/sample/plans/`. |
| T4 | Prototype en script : top 5 des requêtes lentes + `EXPLAIN` + diagnostic par le LLM | F1 | Amine | T2 | 1 | 1 j | `python prototype.py` affiche un diagnostic en français pour 3 requêtes. |
| T5 | Jeu de test : 12 cas de performance + 12 cas texte → SQL | F1, F2, F3 | Wissal | T3 | 2 | 2 j | `tests/eval/cases.yaml` contient 24 cas valides (chargés sans erreur par le script de validation). |
| T6 | Outils de l'agent (`get_slow_queries`, `get_schema`, `run_explain`, `test_hypothetical_index`) et tests unitaires | F1, F2 | Amine | T4 | 2 | 2 j | `pytest tests/tools` passe ; chaque outil a au moins 2 tests. |
| T7 | Graphe LangGraph du diagnostic (F1) | F1 | Amine | T6 | 2 | 1 j | L'agent produit un diagnostic pour les 12 cas de performance sans erreur d'exécution. |
| T8 | API FastAPI : `/slow-queries`, `/analyze/{id}`, `/recommend/{id}` | F1, F2 | Wissal | T7 | 2 | 1 j | Les 3 routes répondent dans `/docs` ; `pytest tests/api` passe. |
| T9 | Recommandation d'index avec vérification HypoPG et seuil de 20 % | F2 | Amine | T7 | 3 | 2 j | Pour Q18, l'agent propose `lineitem(l_orderkey)` avec un gain estimé affiché ; aucun index réel créé. |
| T10 | Texte → SQL : génération, garde-fou sqlglot, rôle lecture seule, route `/ask-sql` | F3 | Wissal | T8 | 3 | 2 j | Une requête `DELETE` générée est rejetée (test) ; 8 des 12 questions donnent le bon résultat. |
| T11 | Interface Streamlit : écrans E1, E2, E3 | F1, F2, F3 | Amine | T8, T9 | 3 | 2 j | Le parcours du livrable 3.4 se déroule de bout en bout sur l'interface. |
| T12 | Dockerfiles API et UI, `docker-compose` complet avec le service `ollama`, GitHub Actions (ruff + pytest avec service PostgreSQL et faux LLM) | Infra | Wissal | T8 | 3 | 1 j | `docker compose up` lance les 4 services ; la CI est au vert sur `main`. |
| T13 | Script d'évaluation automatique des 24 cas et calcul des indicateurs | F1, F2, F3 | Wissal | T5, T10 | 4 | 1 j | `python eval.py` produit `results/metrics.json` avec les 4 indicateurs. |
| T14 | Mesure réelle du gain : création des index proposés, comparaison des temps avant / après | F2 | Amine | T9, T13 | 4 | 1 j | Tableau des gains réels pour les 12 cas de performance dans `results/`. |
| T15 | Démonstration et support de soutenance | – | Amine | T14 | 4 | 1 j | Diaporama prêt et démo répétée une fois en moins de 10 min. |
| T16 | README, rapport final, gel du code (étiquette `v1.0`) | – | Wissal | T13 | 4 | 1 j | README avec installation en 3 commandes ; étiquette `v1.0` posée. |

**4.2 Jalons hebdomadaires**

| Semaine | Jalon démontrable | Tâches qui y mènent |
| :---- | :---- | :---- |
| 1 | Dossier de lancement fusionné, prototype en script | T1, T2, T3, T4 |
| 2 | Agent exposé par l'API, premiers tests | T5, T6, T7, T8 |
| 3 | MVP complet, Docker et CI au vert | T9, T10, T11, T12 |
| 4 | Résultats mesurés, code gelé, soutenance | T13, T14, T15, T16 |

**4.3 Chemin critique et charge**

- Chaîne de tâches dont le moindre retard décale la soutenance : T1 → T2 → T4 → T6 → T7 → T9 → T11, puis T13 → T14 → T15. Le point le plus risqué est T9 (HypoPG) : si l'extension pose problème, repli sur la comparaison des coûts après création réelle de l'index dans une transaction annulée.
- Charge par membre : Amine 11 jours (T1, T4, T6, T7, T9, T11, T14, T15) ; Wissal 10 jours (T2, T3, T5, T8, T10, T12, T13, T16). Écart : 1 jour, inférieur à la limite de 2 jours. La rédaction du dossier (2 livrables chacun) s'ajoute en semaine 1 de façon égale.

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
