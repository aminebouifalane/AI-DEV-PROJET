# Développement et déploiement d'applications intelligentes — Compte rendu de projet

**Titre du projet :** Agent de gestion de base de données (optimisation de PostgreSQL sans LLM)

**Projet N° du catalogue :** 11

**Équipe :** binôme

| Membre | GitHub | Rôle principal |
|---|---|---|
| Amine Bouifalane | `@aminebouifalane` | Infrastructure de la base, caractéristiques, modèles M1 et M2, agent LangGraph, interface Streamlit, démonstration |
| Wissal Faquih | `@wissalfaquih-dotcom` | Coordination, données TPC-H, jeux D1 et D2, modèle M3, API FastAPI, Docker et CI, évaluation, rapport |

**Dépôt :** <https://github.com/aminebouifalane/AI-DEV-PROJET>

**Version rendue :** v1.0 (étiquette Git `v1.0`, posée après la fusion de ce rapport)

**Enseignant :** [à compléter]

**Date :** [à compléter]

> **Règle de ce rapport.** Chaque chiffre vient d'un fichier versionné du dépôt ou de la description d'une pull request
> fusionnée. Sa source est donnée entre crochets, par exemple [`results/metrics.json` : `modeles.M1`] ou [PR #49].
> Aucun chiffre n'a été recalculé pour ce rapport, à deux exceptions signalées : une part de temps calculée à partir
> d'un export versionné (section 7.3, Q18) et la couverture des tests, mesurée pour ce rapport et versionnée dans
> [`results/coverage.txt`]. Les livrables de la semaine 1 (`docs/semaine1/`, L1 à L4) sont figés : leurs erreurs sont
> corrigées ici (section 2.3), pas dans les fichiers.
>
> Format et emplacement : ni L1, ni L4, ni l'issue #29 n'imposent d'emplacement pour le rapport. La source est en
> Markdown (`docs/rapport.md`), cohérente avec le reste de la documentation ; la version PDF (`docs/rapport.pdf`) en est
> l'export (`python scripts/rapport_pdf.py`, après `pip install markdown==3.11.4`).

---

## Résumé

Repérer les requêtes SQL lentes, lire leur plan et choisir un index demande une expertise que peu de développeurs ont.
Nous avons construit un agent qui, sur une base PostgreSQL 16, classe les requêtes coûteuses de `pg_stat_statements`,
prédit la cause de leur lenteur (6 classes), propose des index dont le gain est vérifié par HypoPG avant toute
proposition, et estime le temps d'une requête sans l'exécuter. Il ne modifie jamais la base (rôle en lecture seule).
Sans LLM : trois modèles LightGBM entraînés par nous sur 3 388 plans et 20 700 paires générés depuis une base dérivée de
TPC-H, un graphe d'états LangGraph, une API FastAPI, une interface Streamlit, Docker Compose et GitHub Actions.
Résultat principal : F1 macro de 0,933 pour la cause sur des gabarits jamais vus (règles : 0,706), gain de temps réel
médian de 91,8 % sur les index proposés. 4 objectifs sur 6 sont atteints ; le classement des index (M2) et la cause sur
les requêtes TPC-H réelles (0 sur 3) restent insuffisants.

**Mots-clés :** PostgreSQL, optimisation de requêtes, recommandation d'index, LightGBM, HypoPG, agent LangGraph

---

## Table des matières

1. Introduction
2. Cahier des charges
3. Données
4. Architecture
5. Implémentation
6. Qualité logicielle et déploiement
7. Évaluation
8. Sécurité, risques et éthique
9. Gestion de projet
10. Conclusion et perspectives

Références · Annexe A (installation et reproduction) · Annexe B (prompts) · Annexe C (extrait du jeu de test) ·
Annexe D (déclaration d'utilisation d'outils d'IA générative)

---

## 1. Introduction

*Rédaction : Amine Bouifalane (proposition d'après l'historique Git : auteur de L1, PR #9)*

### 1.1 Contexte et problème

Dans une équipe de développement, les lenteurs d'une application viennent souvent de quelques requêtes SQL mal écrites
ou privées d'index. Aujourd'hui, le développeur ou le DBA doit repérer ces requêtes à la main dans
`pg_stat_statements`, lancer `EXPLAIN ANALYZE` et lire un plan parfois long de plusieurs centaines de lignes, puis
deviner quel index créer et le tester. Ce travail demande une expertise que peu de développeurs ont, et il est rarement
fait avant un incident en production [L1, 1.1].

### 1.2 Objectif

Construire un agent qui repère les requêtes les plus coûteuses d'une base PostgreSQL, identifie la cause de leur lenteur
grâce à un classifieur entraîné par nous, et propose l'index au meilleur gain, **vérifié par un index hypothétique avant
toute proposition, sans jamais modifier la base** [L1, 1.2].

### 1.3 Utilisateurs cibles et scénario d'usage

**Utilisateurs :** développeurs back-end et DBA juniors qui maintiennent une base PostgreSQL [L1, 1.3].

**Scénario principal (F1 puis F2).** L'utilisateur ouvre l'interface (écran E1) et voit les 10 requêtes les plus
coûteuses, avec une cause estimée sans exécution. Il clique sur « Analyser » : l'agent exécute
`EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` sur un exemplaire concret de la requête dans une transaction en lecture seule,
M1 donne la cause, sa confiance et les 3 caractéristiques décisives, et des gabarits rédigent l'explication. Si la cause
relève d'un index, M2 classe les candidats, HypoPG vérifie les 3 meilleurs, et seuls ceux dont le gain vérifié dépasse
20 % sont proposés (écran E2). L'utilisateur copie le script `CREATE INDEX` et reste seul à décider de l'appliquer.

**Scénario secondaire (F3).** Avant de mettre une requête en production, l'utilisateur la colle dans l'écran E3 : M3
estime son temps à partir du plan `EXPLAIN` (la requête n'est jamais exécutée), M1-est signale la cause probable si elle
risque d'être lente.

### 1.4 Plan du rapport

La section 2 compare le MVP validé en semaine 1 à ce qui a été livré ; la section 3 décrit les données (base, D1, D2,
jeu de test) ; les sections 4 et 5 présentent l'architecture et l'implémentation ; la section 6 la qualité logicielle et
le déploiement ; la section 7 l'évaluation face aux objectifs de L1, avec l'analyse des trois échecs ; la section 8 les
risques et garde-fous ; la section 9 la gestion de projet ; la section 10 le bilan et les perspectives.

---

## 2. Cahier des charges

*Rédaction : Amine Bouifalane (proposition : L1, PR #9)*

### 2.1 Fonctionnalités du MVP

**Table 1 : fonctionnalités du MVP**

| N° | Fonctionnalité | Prévue en S1 [L1, 1.4] | État final |
|---|---|---|---|
| F1 | Top des requêtes (`pg_stat_statements`), plan `EXPLAIN (ANALYZE, BUFFERS)`, cause parmi 6 classes par **M1** (ou **M1-est** sans exécution), explication en français par gabarits | Oui, indispensable | **Livrée** [PR #53, #54, #55]. Objectif de M1 atteint (0,933) ; objectif de l'agent sur la cause manqué (7 sur 12, section 7) |
| F2 | Index candidats (sqlglot), gain prédit par **M2**, 3 meilleurs vérifiés par HypoPG, proposition seulement si le gain vérifié dépasse 20 % | Oui, indispensable | **Livrée** [PR #53]. Objectif de M2 manqué (top-1 0,388) ; gain réel médian 91,8 % |
| F3 | Temps d'exécution estimé par **M3** à partir du plan `EXPLAIN`, sans exécution | Oui, souhaitable | **Livrée** [PR #52, #54]. Objectif atteint sur les gabarits mis de côté ; R² 0,564 sur les plans normaux |

**Contrainte de l'enseignant : aucun LLM ni modèle pré-entraîné dans l'agent.** Les trois modèles (M1, M2, M3, plus la
variante M1-est) sont des LightGBM entraînés par nous ; LangGraph sert uniquement de graphe d'états ; les explications
sont des gabarits de texte [L1, 1.5].

Architecture livrée : base PostgreSQL 16 avec `pg_stat_statements` et HypoPG (Docker), agent LangGraph (`src/agent/`),
API FastAPI (`/slow-queries`, `/analyze/{queryid}`, `/recommend/{queryid}`, `/estimate`), interface Streamlit qui ne
parle qu'à l'API (E1, E2, E3, page « Modèles »), Docker Compose à 3 services, GitHub Actions [PR #53 à #56].

### 2.2 Exigence liée à la taille de l'équipe

Sans objet (binôme).

### 2.3 Hors périmètre et écarts avec la semaine 1

**Hors périmètre, inchangé depuis L1 (1.6) :** LLM et génération de SQL depuis le langage naturel ; application
automatique d'un index ou de toute modification de structure ; SGBD autres que PostgreSQL ; réglage des paramètres du
serveur ; réécriture automatique des requêtes ; surveillance continue et authentification de l'interface.

**Écarts entre la conception et la mesure.**

1. **Q18 : valeurs illustratives de L3 contre valeurs mesurées.** L3 annonçait des valeurs **illustratives**
   (avertissement de L3, ligne 9), sauf le gain et les coûts HypoPG, mesurés le 1er décembre (L3, ligne 211).

   | Élément (L3, 3.3 et 3.4) | Annoncé dans L3 | Mesuré | Source |
   |---|---|---|---|
   | Part du temps total de Q18 (E1) | 38 % | 20,4 % du temps de `tpch` dans l'export de T3, 1re place | calcul sur `data/workload/pg_stat_statements.csv` (chiffre calculé pour ce rapport ; requêtes de plus de 180 s absentes de l'export) |
   | Cause prédite | `index_manquant` (91 %) | `jointure_inadaptee` (0,981) | `results/t10_q18.json`, PR #53 |
   | Classement de l'index par M2 | `lineitem (l_orderkey, l_quantity)` en 1er | hors du domaine de M2 ; s'il le voyait, 7e sur 17 (gain prédit 16,1) | `docs/t10-combinaison.md`, section 3 |
   | Origine des candidats (L3, 3.1, étape 5) | `WHERE`, `JOIN`, `ORDER BY` | plus une famille « clé de `GROUP BY` + colonne agrégée » | PR #53 |
   | Gain HypoPG | 43,9 % (672 564 → 377 519) | 43,9 % (672 597 → 377 554) | PR #53 ; écart de 0,01 % attribué aux `CREATE INDEX` de T8 (`reltuples`) |

2. **Critère de T10 dans L4.** Le critère (« pour Q18, l'agent renvoie l'index `lineitem (l_orderkey, l_quantity)`
   vérifié par HypoPG, gain > 20 % ») est **atteint, mais uniquement grâce à une règle conçue après avoir vu Q18**
   (section 7.2, décision 1). Tel qu'il était écrit, il était incompatible avec la définition des candidats de L3 : le
   générateur de D2 ne produit pas cet index, car `l_quantity` n'apparaît que dans `HAVING sum(l_quantity)` [PR #53].
   Q18 montre que la chaîne fonctionne de bout en bout ; il ne prouve ni la valeur de M2 ni celle de la règle.
3. **Seuil d'alerte de F3 jamais atteint par M3.**
   - L3 (E3) prévoyait une alerte « si la requête risque d'être lente ». Le seuil retenu, fixé avant toute mesure, est
     `SLOW_MS` = 30 s, repris de `scripts/run_workload.py` [`results/m3_metrics.json` : `seuil_lenteur`].
   - **Aucun plan de D1 ne dépasse 30 s** (temps maximal : 9,9 s) [même clé, `plans_d1_au_dessus` = 0,
     `temps_max_d1_ms`].
   - Sur **tous les cas mesurés**, la borne haute de la fourchette reste sous 30 s : au plus 19,5 s (Q20 à SF 0,1)
     [`results/m3_workload_check.json`], 10,9 s et 16,0 s pour Q17 et Q20 à SF 1 [PR #54]. **L'alerte ne s'est donc
     jamais déclenchée, y compris sur Q17 et Q20**, qui prennent réellement 16,6 s et plus de 60 s.
   - En théorie, la borne haute de la fourchette peut atteindre 264 s [`results/m3_metrics.json` :
     `seuil_lenteur.borne_haute_fourchette_ms`] ; en pratique, c'est le signal « hors domaine » (SubPlan) qui avertit
     l'utilisateur.
4. **CI sans TPC-H** : TPC-H n'est pas versionnée et sa génération est trop longue. Les tests TPC-H, agent, API et
   interface avec base ne tournent qu'en local ; la non-régression de M1 en CI porte sur un échantillon de 120 plans qui
   mêle entraînement et test, et **n'est pas une évaluation** [PR #56].
5. **Q20 classée par M1, pas par M1-est** : `cases.yaml` prévoyait un repli sur le plan estimé ; avec le délai par
   défaut du rôle, son `EXPLAIN ANALYZE` a abouti en 44,5 s. Le jeu de test étant figé, il n'a pas été corrigé [PR #57].
6. **Gain réel sur 4 cas, pas 12** : L1 parle des « 12 cas lents » ; 8 n'ont reçu aucune proposition, donc aucun gain
   mesurable. La médiane porte sur 4 cas, selon une définition figée avant la mesure [PR #58].
7. **Installation** : `docker compose up` lance les 3 services en 3 commandes, mais la base TPC-H doit être générée et
   chargée à part (trois commandes de plus, annexe A).
8. **Mémoire de la VM Docker** (3,67 Go sur notre poste) : `/recommend` sur Q18 prend 97,7 s dans le conteneur contre
   15,3 s hors Docker [PR #56].
9. **Calendrier** : voir section 9.1.

**Corrections à reporter sur les livrables figés** (ancienne annexe A de ce rapport) :

| Livrable | Passage | Correction |
|---|---|---|
| L3, 3.4 | « cause prédite "index manquant" (91 %) » | Mesuré : `jointure_inadaptee` (0,981) [PR #53] |
| L3, 3.4 | « M2 classe `lineitem (l_orderkey, l_quantity)` en premier » | Candidat hors du domaine de M2, vérifié d'office par HypoPG ; M2 le classerait 7e [`docs/t10-combinaison.md`] |
| L3, 3.4 | « Q18 en tête avec 38 % du temps total » | Valeur illustrative ; 20,4 % dans l'export de T3 (écart 1 ci-dessus) |
| L3, 3.1, étape 5 | Candidats des `WHERE`, `JOIN`, `ORDER BY` | Ajouter la famille « clé de `GROUP BY` + colonne agrégée » [PR #53] |
| L4, 4.1, T10 | Critère Q18 | Préciser que l'index vient de la famille hors domaine, pas d'un classement par M2 [PR #53] |
| L4, 4.1 et 4.2 | Calendrier sur 4 semaines | Semaines 2 à 4 réalisées du 2 au 4 décembre 2026 (section 9.1) |
| L4, 4.1, T11 | « Dépend de T7 » | Dépend aussi de T10 et T15 [PR #54] |

---

## 3. Données

*Rédaction : Wissal Faquih (proposition : L2, T2, T3, T5, T8 ; PR #30, #31, #32, #46, #47)*

### 3.1 Source, licence et description

**Table 2 : sources de données**

| Source | Licence | Volume | Format | Données personnelles |
|---|---|---|---|---|
| Base dérivée de TPC-H, générée par `dbgen` 2.14.0, SF 0,1 (`tpch_sf01`) et SF 1 (`tpch`) | EULA du TPC 2.2 (usage académique sans position commerciale, clause 4(c)(2)) [L2, 2.6] | `lineitem` = 600 572 et 6 001 215 lignes ; environ 1,1 Go généré | Fichiers `.tbl` chargés dans PostgreSQL ; extrait de 100 lignes par table dans `data/sample/` | Aucune (données synthétiques) |
| Charge de travail (T3) | Produite par l'équipe | 22 requêtes TPC-H + `orders_skew` | `data/workload/queries.jsonl`, export de `pg_stat_statements` | Aucune |
| D1 : plans étiquetés (T5) | Produit par l'équipe | 3 388 plans | JSON par plan + `plans_meta.csv`, `plans_features.csv` (non versionnés, régénérables) | Aucune |
| D2 : paires (requête, index) (T8) | Produit par l'équipe | 20 700 paires | `data/d2/index_gains.csv` (non versionné, régénérable) | Aucune |

Base : clés primaires seules [L4, T2 ; PR #58 pour le contrôle par `count(*)`]. Nous écrivons « base dérivée de
TPC-H » et ne présentons jamais nos mesures comme des résultats TPC-H [L2, 2.6].

### 3.2 Prétraitement

- **Base.** Génération reproductible (empreintes SHA-256 dans `scripts/tpch.sha256`), chargement par `COPY`, clés
  primaires ajoutées après chargement, `VACUUM (FREEZE, ANALYZE)` pour que l'autovacuum ne modifie pas les plans ;
  échec au moindre écart de volume ou à la présence d'un index secondaire [PR #30]. Table `orders_skew` ajoutée (30 %
  des commandes sur 1 % des clients) pour créer de vrais cas de mauvaise estimation [L2, 2.2].
- **D1 (M1, M1-est, M3).** 3 388 plans, 30 gabarits, 6 classes, aux deux échelles ; plan estimé et plan mesuré pour
  chaque requête [PR #46].

  | Classe | SF 0,1 | SF 1 | Total |
  |---|---:|---:|---:|
  | saine | 290 | 290 | 580 |
  | index_manquant | 276 | 276 | 552 |
  | tri_disque | 278 | 272 | 550 |
  | jointure_inadaptee | 248 | 310 | 558 |
  | mauvaise_estimation | 247 | 323 | 570 |
  | fonction_colonne | 289 | 289 | 578 |
  | **Total** | **1 628** | **1 760** | **3 388** |

  Le périmètre complet de L4 est tenu (≥ 3 000 plans, environ 500 par classe, deux échelles) : **le repli de L4 (4.3)
  n'a pas été déclenché**. Nettoyage : une requête est gardée seulement si le défaut introduit est visible dans le
  plan ; taux de rejet de 62,7 % pour `jointure_inadaptee` et de 52,0 % pour `mauvaise_estimation` [PR #46].
- **Caractéristiques (T6).** 25 caractéristiques extraites du plan JSON par `src/features.py` : 15 `est_*` (plan estimé
  seul) et 10 `act_*` (mesurées par `ANALYZE`), avec des tests anti-fuite ; M1-est, M2 et M3 n'utilisent que les `est_*`
  [PR #48 ; `src/features.py`].
- **D2 (M2).**
  - **20 700 paires** sur 2 808 requêtes lentes de D1 ; 26,7 % ont un gain HypoPG supérieur à 20 %, 49 % un gain nul
    [PR #47]. Les index qui doublent la tête d'une clé primaire sont écartés [L2, 2.2].
  - **50 confirmations réelles** (index créé, puis supprimé) : écart médian HypoPG / coût réel de 0,14 point, HypoPG /
    temps réel de 19,45 points ; accord sur la décision « > 20 % » de 94 % en coût et de 80 % en temps
    [`results/d2_confirmation.json` : `tous`]. L'échantillon est stratifié autour de 20 % et **non représentatif de
    D2**.
  - **D1 et D2 ne viennent pas des mêmes plans** : D1 vient de plans volontairement dégradés (défauts introduits,
    `work_mem` modifié), alors que D2 (`cost_before`) et les variables de M2 viennent du plan normal, avec les réglages
    du serveur, rejoué en T9 [PR #50].
- **Découpage.** Validation croisée `GroupKFold` par gabarit ; 6 gabarits mis de côté (t05, t11, t14, t19, t21, t23),
  couvrant les 6 classes, jamais utilisés à l'entraînement et évalués une seule fois [PR #49, #50, #52].

### 3.3 Jeu de test

- **Taille :** 24 cas (`tests/eval/cases.yaml`) : 12 cas lents (Q17, Q18, Q20 de TPC-H et 9 requêtes h01 à h09 écrites
  par nous) et 12 cas sains (9 requêtes TPC-H et h10 à h12) [PR #57].
- **Origine :** hors des 30 gabarits de D1, sur les bases `tpch` et `tpch_sf01`.
- **Réponses attendues :** cause et, le cas échéant, index attendu, écrits avant le premier passage ; le jeu a été
  commité seul, son sha256 est dans `results/metrics.json`. Les étiquettes « saine » sont contrôlées par `check_label`
  ; les index attendus ont été vérifiés par mesure réelle en T16 [PR #57, #58].
- **Extrait :** 10 cas en annexe C ; détail des 24 cas dans `results/t14_cas.json`.

---

## 4. Architecture

*Rédaction : Amine Bouifalane (proposition : L3, T10 ; PR #19, #33, #53)*

![Figure 1 : architecture du système](figures/architecture.png)

**Figure 1 : architecture du système.** Source Mermaid : [`docs/figures/architecture.mmd`](figures/architecture.mmd),
reprise de la vue A de L3 (3.1) et mise à jour d'après le code livré (règles de T4 en second avis, noms des nœuds du
graphe). Export : `npx -y @mermaid-js/mermaid-cli@11 -i docs/figures/architecture.mmd -o docs/figures/architecture.png
-b white -s 2`.

### 4.1 Composants

**Table 3 : composants**

| Composant | Technologie | Alternative écartée | Justification |
|---|---|---|---|
| Base analysée | PostgreSQL 16 + `pg_stat_statements` + HypoPG (image Docker `db/`) | Créer réellement chaque index candidat pour mesurer le gain | HypoPG donne le coût avec index sans rien écrire : compatible avec la lecture seule et des milliers de mesures en quelques minutes. Le coût réel reste confirmé sur 50 cas (3.2) |
| Données | Base dérivée de TPC-H (SF 0,1 et SF 1) | Pagila (repli de L2, 2.4) | TPC-H donne 22 requêtes de référence et un volume suffisant pour des écarts de temps nets ; Pagila est bien plus petite et sans requêtes de référence |
| Identité de l'agent | Rôle `readonly_user` (lecture seule par défaut, aucun droit de création, `statement_timeout` 120 s) | Lecture seule assurée par le seul code de l'agent | Les droits garantissent la lecture seule même si le code se trompe ; vérifié par 13 tests (T1) |
| Modèles M1, M1-est | LightGBM (classification, 6 classes) | Random Forest | Comparés en validation croisée : F1 macro 0,9147 contre 0,9094 pour M1, 0,8126 contre 0,8027 pour M1-est [`results/m1_cv_search.csv`] |
| Modèle M2 | LightGBM (régression du gain) | Règle de DBA sans apprentissage | Choix de L1 ; la règle fait mieux en top-1 (0,420 contre 0,388) : c'est un échec analysé en 7.3 |
| Modèle M3 | LightGBM sur le log du temps, `est_*` seules | Régression linéaire coût → temps | R² 0,793 contre 0,730, erreur relative médiane 28,7 % contre 66,8 % [`results/metrics.json` : `modeles.M3`] |
| Candidats d'index | sqlglot (colonnes `WHERE`, `JOIN`, `ORDER BY`, `GROUP BY`) | Expressions régulières sur le texte SQL | Arbre syntaxique fiable sur les sous-requêtes et alias |
| Orchestration | LangGraph, graphe d'états sans LLM | Agent piloté par un LLM (Qwen via Ollama, version 1 du projet) | Interdit par la contrainte de l'enseignant ; un graphe explicite se teste et s'explique |
| Explications | Gabarits de texte en français | Génération par un modèle de langage | Texte déterministe, vérifiable, sans LLM |
| API | FastAPI + Pydantic | Flask | Imposé par le cadrage ; validation des entrées et OpenAPI (`/docs`) automatiques |
| Interface | Streamlit, client de l'API seulement | Front-end JavaScript | Python pur, rapide à construire pour un binôme |
| Déploiement et CI | Docker Compose (3 services), GitHub Actions | Installation manuelle, CI externe | Imposé par le cadrage ; l'environnement se lance en une commande et chaque PR est vérifiée |

### 4.2 Parcours d'une requête

En suivant la figure 1 (scénario F1 + F2) :

1. Dans E1, l'utilisateur clique sur « Analyser » : l'**interface** appelle `GET /recommend/{queryid}` ; l'**API** valide
   l'identifiant et ouvre une connexion avec `DB_URL` en refusant tout autre rôle que `readonly_user`.
2. `obtenir_plan` : `run_explain` lit l'exemplaire exécutable de `data/workload/queries.jsonl` (le texte de
   `pg_stat_statements` contient des `$1`) et exécute `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` ; sans exemplaire,
   `EXPLAIN (GENERIC_PLAN)` et M1-est.
3. `diagnostiquer` : `extract_features` (même code qu'à l'entraînement) ; **M1** donne la cause, la confiance et les
   3 caractéristiques décisives ; les règles de T4 donnent un second avis ; le plan est marqué « hors domaine » s'il
   contient un SubPlan.
4. Si la cause relève d'un index (ou si les règles disent `index_manquant`) : `classer_candidats` (sqlglot, `pg_stats`,
   **M2**, 3 meilleurs, plus la famille « clé de `GROUP BY` + colonne agrégée » toujours vérifiée) puis
   `verifier_hypopg` (`test_hypothetical_index`, `hypopg_reset()` après chaque candidat). Seuls les gains vérifiés
   supérieurs à 20 % sont proposés.
5. `rediger` : les gabarits produisent l'explication ; l'API renvoie le JSON ; l'interface affiche E2.

Parcours F3 : `POST /estimate` → contrôle sqlglot (un seul `SELECT`) → `EXPLAIN` seul → `est_*` → **M3** (temps et
fourchette) et **M1-est** si la borne haute dépasse `SLOW_MS` → E3.

### 4.3 Agents et orchestration

Un seul agent, sans LLM : un graphe d'états LangGraph (`src/agent/graph.py`) à 5 nœuds, `obtenir_plan` →
`diagnostiquer` → (`classer_candidats` → `verifier_hypopg`) → `rediger`, avec une branche conditionnelle après le
diagnostic. Les nœuds échangent un état typé (`AgentState` : SQL, plan, caractéristiques, diagnostic, classement,
recommandation, explication). Outils appelables, tous en lecture seule (`src/agent/tools.py`) : `get_slow_queries`,
`get_schema`, `run_explain`, `extract_features`, `list_index_candidates`, `test_hypothetical_index`. Aucun outil ne peut
modifier la structure : les droits de `readonly_user` l'interdisent de toute façon (section 8.1).

---

## 5. Implémentation

*Rédaction : Amine Bouifalane (5.1, 5.3 ; proposition : T10, T12) et Wissal Faquih (5.2 ; proposition : T11, PR #54)*

### 5.1 Organisation du dépôt

```text
db/            image PostgreSQL 16 + HypoPG, init.sql (rôle readonly_user)
docker/        Dockerfiles de l'API et de l'interface
src/
  features.py  25 caractéristiques est_* / act_* (même code à l'entraînement et en production)
  candidates.py, index_features.py   candidats d'index (sqlglot) et variables de M2
  rules.py     règles de T4 (référence de M1, second avis)
  m3.py        chargement et prédiction de M3 (est_* seules)
  agent/       graphe LangGraph, outils, diagnostic, recommandation, gabarits d'explication
  api/         API FastAPI (main.py)
  ui/          interface Streamlit (app.py), client de l'API
scripts/       TPC-H, charge, générateurs D1 et D2, entraînements, gains réels, vérification avant démo
models/        m1.joblib, m1_est.joblib, m2.joblib, m3.joblib (versionnés)
results/       métriques et résultats versionnés (metrics.json, m*_metrics.json, coverage.txt…)
tests/         pytest : sans base, db/, api/, ui/, eval/cases.yaml (jeu de test de 24 cas)
data/          sample/ et workload/ versionnés ; raw/, d1/, d2/ non versionnés (régénérables)
docs/          livrables de la semaine 1, rapport, figures, fiches des modèles, décisions de T9, T10, T16
eval.py        évaluation sur le jeu de test → results/metrics.json
```

### 5.2 API

**Table 4 : routes de l'API** (`src/api/main.py`, documentation OpenAPI sur `/docs`)

| Méthode | Route | Rôle |
|---|---|---|
| GET | `/health` | État de l'API |
| GET | `/slow-queries?n=10&db=tpch&refresh=false` | Écran E1 : top n de `pg_stat_statements`, cause estimée sans exécution (M1-est), en cache |
| GET | `/analyze/{queryid}?db=tpch` | F1 : plan, cause (M1 si exécuté, sinon M1-est), confiance, 3 caractéristiques décisives, second avis des règles, explication ; sans HypoPG |
| GET | `/recommend/{queryid}?db=tpch` | F1 + F2 : agent complet ; index proposés seulement si le gain vérifié par HypoPG dépasse 20 % |
| POST | `/estimate` (`{"sql": "...", "db": "tpch"}`) | F3 : `EXPLAIN` seul, M3 estime le temps et sa fourchette ; alerte avec la cause probable (M1-est) au-delà de `SLOW_MS` |

Codes d'erreur : 422 entrée invalide, 404 `queryid` absent, 503 base injoignable, rôle refusé ou modèle absent, 504
délai dépassé.

### 5.3 Extraits significatifs

**Extrait 1 : l'API refuse tout autre rôle que `readonly_user`** (`src/api/main.py`)

```python
def connect(db: str) -> psycopg.Connection:
    conn = psycopg.connect(make_conninfo(db_url(), dbname=db), autocommit=True, connect_timeout=5)
    # Rôle lu dans la session, sans requête : rien n'est enregistré dans pg_stat_statements,
    # même quand le rôle est refusé (DB_ADMIN_URL n'a pas track = none).
    role = conn.info.user
    if role != AGENT_ROLE:
        conn.close()
        raise RoleRefuse(role)
    return conn
```

La lecture seule n'est pas qu'une promesse du code de l'agent : même si `DB_URL` pointait par erreur vers un compte
administrateur, l'API refuserait de démarrer puis chaque requête (code 503). Le rôle est lu sans requête SQL pour ne
pas polluer le classement que l'agent lit lui-même.

**Extrait 2 : vérification HypoPG, `hypopg_reset()` toujours appelé** (`src/agent/tools.py`)

```python
def test_hypothetical_index(conn, sql: str, cand: Candidate, cost_before: float) -> dict:
    try:
        (_, name) = conn.execute(
            "SELECT indexrelid, indexname FROM hypopg_create_index(%s)", (cand.ddl,)
        ).fetchone()
        plan = _explain(conn, sql, "FORMAT JSON", None)
    finally:
        conn.execute("SELECT hypopg_reset()")
    after = total_cost(plan)
    used = any(n.get("Index Name") == name for n, _ in iter_nodes(plan_root(plan)))
    return {"ddl": cand.ddl + ";", "cout_avant": cost_before, "cout_apres": after,
            "gain_pct": (cost_before - after) / cost_before * 100 if cost_before else 0.0,
            "index_utilise": used}
```

Le `finally` garantit qu'aucun index hypothétique ne survit à une erreur et ne fausse le candidat suivant ; le gain suit
la formule imposée, `(coût avant − coût après) / coût avant × 100`. (Extrait condensé : signature et dictionnaire de
retour abrégés.)

**Extrait 3 : M3 refuse toute caractéristique mesurée** (`src/m3.py`)

```python
def load_m3(path: Path = DEFAULT_PATH) -> dict:
    bundle = joblib.load(path)
    bad = [f for f in bundle["features"] if f not in EST_FEATURES]
    if bad:
        raise ValueError(f"M3 ne doit utiliser que des est_* : {bad}")
    return bundle
```

M3 prédit le temps **avant** exécution : une caractéristique `act_*` (connue seulement après `ANALYZE`) serait une fuite
de la cible. Le contrôle est fait au chargement, en plus des tests anti-fuite de l'entraînement
(`test_no_leak_act_values_change_nothing`).

---

## 6. Qualité logicielle et déploiement

*Rédaction : Wissal Faquih (proposition : T13, PR #56)*

### 6.1 Tests

- **Outils :** pytest, ruff (`ruff check`, `ruff format --check`), pytest-cov pour la couverture.
- **Types :** tests unitaires sans base (caractéristiques, candidats, règles, entraînements sur échantillon, anti-fuite
  `est_*` / `act_*`, client et formatage de l'interface) ; tests d'intégration contre la base (`tests/db/` : droits de
  `readonly_user`, volumes TPC-H, `queryid` à jour, agent sur Q18 ; `tests/api/`, `tests/ui/`) ; test de non-régression
  de M1 sur les modèles versionnés ; jeu de test de l'agent (`eval.py`, 24 cas, section 7).
- **Nombre :** **478 tests, tous passés** avec la base et TPC-H (`REQUIRE_DB=1 REQUIRE_TPCH=1`), en 200 s
  [`results/coverage.txt`].
- **Couverture mesurée :** **95 % sur `src/`** (code de l'agent, de l'API et de l'interface) ; **64 %** en incluant
  `scripts/`, `eval.py` et `prototype.py`, dont les générateurs longs de D1 et D2 et le chargement de TPC-H ne sont pas
  rejoués par les tests [`results/coverage.txt`].

```bash
pip install pytest-cov==7.1.0
REQUIRE_DB=1 REQUIRE_TPCH=1 python -m pytest -q --cov=src --cov=scripts --cov=eval --cov=prototype --cov-report=term
python -m coverage report --include='src/*'      # couverture de src/ seul
```

### 6.2 Intégration continue

Workflow `.github/workflows/ci.yml`, sur chaque PR et chaque push sur `main` :

1. job « ruff, pytest (sans base puis base db/), non-régression M1 » : installation de `requirements.txt`, `ruff check`
   et `ruff format --check`, non-régression de M1 et M1-est, pytest sans base, construction et démarrage de l'image
   `db/`, pytest contre la base (`REQUIRE_DB=1`) sur `tests/db`, `tests/api`, `tests/ui` ;
2. job « images api et ui » : construction des deux images, puis contrôle qu'aucun secret (`.env`, mot de passe de
   développement) n'y figure.

Exécution réussie (les deux jobs) sur le dernier commit de `main` avant ce rapport (d00fb14, 4 décembre 2026) :
<https://github.com/aminebouifalane/AI-DEV-PROJET/actions/runs/47437616321>. Limite : TPC-H n'est pas chargée en CI
(section 2.3, écart 4).

### 6.3 Conteneurisation et lancement

`docker-compose.yml` : 3 services, `db` (PostgreSQL 16 + HypoPG, image `db/`), `api` (FastAPI, port 8000) et `ui`
(Streamlit, port 8501), ports publiés sur `127.0.0.1` seulement ; l'API et l'interface se connectent avec
`readonly_user`.

```bash
cp .env.example .env
docker compose up -d --build      # attendre que db soit (healthy)
# API : http://127.0.0.1:8000/docs · interface : http://127.0.0.1:8501
docker compose stop               # toujours avant d'éteindre le poste
```

Préparation des données (une fois) : annexe A.

### 6.4 Suivi des expériences et des données

**MLflow et DVC : non utilisés.** Justification :

- **Données régénérables de façon déterministe** : TPC-H est contrôlée par ses empreintes sha256
  (`scripts/tpch.sha256`), D1 et D2 sont produits par des scripts à graine fixe à partir de cette base ; un DVC
  n'apporterait que le stockage de fichiers que nous savons reproduire.
- **Petits modèles versionnés dans Git** : `models/*.joblib` et leurs métriques (`results/m*_metrics.json`,
  `results/m*_cv_search.csv` pour toute la grille de recherche) sont versionnés avec le code qui les produit.
- **Entraînements identiques** : deux entraînements de M1, M2 et M3 donnent des fichiers identiques [PR #49, #50, #52].
- **Tentative MLflow abandonnée** : l'issue #61 (« T19 : suivi des expériences avec MLflow », hors L4) prévoyait un suivi
  local des entraînements, activé seulement sur option, avec une preuve de non-régression (sha256 des modèles et
  métriques identiques après réentraînement). Elle a été fermée le 4 décembre 2026 sans être réalisée : le
  réentraînement avec suivi ne pouvait pas être vérifié avant la remise. MLflow reste une perspective (section 10.3).

---

## 7. Évaluation

*Rédaction : Wissal Faquih (7.1, 7.2 ; proposition : T14, PR #57) et Amine Bouifalane (7.3 ; proposition : T16, PR #58)*

### 7.1 Résultats

Source unique : `results/metrics.json`, produit par `python eval.py` (T14) ; la ligne « gain réel » y est recopiée de
`results/real_gains.json` (T16).

**Table 5 : indicateurs de L1 (1.9)**

| Indicateur | Cible | Résultat | Atteint | Source |
|---|---|---|---|---|
| M1 : F1 macro, 6 gabarits mis de côté | ≥ 0,85 et > règles | **0,933** (règles : 0,706) | oui ✅ | `modeles.M1` |
| M2 : top-1 ; Spearman global | ≥ 0,70 ; ≥ 0,7 | **0,388 ; 0,590** | non ❌ | `modeles.M2` |
| M3 : R² sur log du temps ; erreur relative médiane | ≥ 0,7 ; ≤ 50 % | **0,793 ; 28,7 %** | oui ✅ | `modeles.M3` |
| Agent : cause correcte sur les 12 cas lents | ≥ 9 sur 12 | **7 sur 12** | non ❌ | `agent.cause_cas_lents` |
| Agent : gain de temps réel médian | ≥ 50 % | **91,8 %** (sur 4 cas) | oui ✅ | `agent.gain_temps_reel_median` |
| Agent : modifications de structure | 0 | **0** | oui ✅ | `agent.modifications_de_structure` |

**Bilan : 4 objectifs atteints sur 6, 2 manqués (M2 et la cause donnée par l'agent).** Les réussites et les échecs
sont détaillés avec le même niveau de précision.

**Réussites.**

- **M1** : F1 macro 0,933 sur 815 plans de 6 gabarits jamais vus (SF 0,1 : 0,906 ; SF 1 : 0,954), contre 0,706 pour
  les règles de T4. M1-est (sans exécution) : 0,775, sans seuil fixé par L1 [PR #49 ; `results/m1_metrics.json`].
- **M3** : R² 0,793 et erreur relative médiane 28,7 %, contre 0,730 et 66,8 % pour la référence coût → temps
  [`results/metrics.json` : `modeles.M3`].
- **Gain réel** : médiane de 91,8 % sur les 4 cas lents ayant reçu une proposition (q17 100,0 %, q18 88,2 %, h01 95,5 %,
  h04 77,0 %) ; 82,8 % sur les 8 index proposés pour ces cas [`results/real_gains.json` : `resultats`]. Les 5 index
  proposés sur des cas sains donnent tous un gain réel supérieur à 20 % (38,8 à 95,0 %) : ce ne sont pas de fausses
  alertes. L'étiquette « saine » de ces cas était trop optimiste dans une base qui n'a que ses clés primaires : c'est
  une limite du jeu de test.
- **Lecture seule** : aucun index ajouté ni supprimé ; `pg_class` et `pg_stat_statements` identiques avant et après
  sur les deux bases ; aucun index hypothétique restant [`results/metrics.json` : `agent.modifications_de_structure`].

### 7.2 Protocole

- **Jeux de test :** 6 gabarits mis de côté de D1 et D2 pour M1, M1-est, M2 et M3 (815 plans pour M1) ; jeu de 24 cas
  de l'agent (section 3.3) ; 45 requêtes de `queries.jsonl` aux réglages normaux pour M3 (7.3, échec 3) ; 50
  confirmations réelles de D2.
- **Nombre d'exécutions :** un seul passage de `eval.py` sur le jeu de test, après son commit [PR #57] ; gains réels
  mesurés en cache chaud selon une définition commitée avant la mesure [PR #58].
- **Matériel :** une seule machine (Windows, Docker Desktop, PostgreSQL 16.16), VM Docker de 3,67 Go [L2, 2.2 ;
  PR #56].
- **Modèles et paramètres :** LightGBM, graine fixe (42), hyperparamètres choisis par `GroupKFold` par gabarit (grilles
  complètes dans `results/m*_cv_search.csv`) ; seuil de proposition d'index : gain vérifié > 20 % ; `SLOW_MS` = 30 s ;
  délai du rôle : 120 s.

**Garde-fous contre le réglage sur le test**, appliqués à chaque étape :

- 6 gabarits mis de côté (t05, t11, t14, t19, t21, t23), évalués une seule fois [PR #49, #50, #52] ;
- règle de référence de M2 commitée avant tout calcul [`docs/t9-regle-reference.md`, PR #50] ;
- décisions de l'agent écrites avant la mesure de Q18, avec leur sha256 [`docs/t10-combinaison.md`, section 5] ;
- jeu de test de 24 cas **figé**, commité seul avant le premier passage [PR #57, sha256 dans `results/metrics.json`] ;
  un seul passage ;
- définition du gain réel commitée seule avant la mesure [PR #58, commit 9ff217f] ;
- graines fixes (42) ; deux entraînements de M1, M2 et M3 donnent des fichiers identiques [PR #49, #50, #52].

**Décisions prises après avoir vu des données.** Elles sont signalées comme telles : les résultats qu'elles touchent ne
peuvent pas servir à prouver leur valeur.

1. **Règle « clé de `GROUP BY` + colonne agrégée » (T10).** Le besoin a été révélé par la mesure de Q18 en préparant
   T10 ; ces candidats, hors du domaine de M2, sont toujours vérifiés par HypoPG. La règle est générale, mais **Q18 ne
   peut pas servir de preuve de sa valeur**. Les décisions ont été écrites avant la mesure finale de Q18 (sha256 du
   document dans `docs/t10-combinaison.md`), sans réglage après [PR #53].
2. **Cause attendue de Q18 dans le jeu de test (T14).** Elle a été justifiée par le remède mesuré en T10 (gain HypoPG
   de 43,9 %), alors que la réponse de M1 était déjà connue. C'est pourquoi `metrics.json` donne aussi le score sans Q18
   (7 sur 11) [PR #57].
3. **Piste « règles prioritaires hors domaine », non appliquée.** Afficher la cause des règles quand le plan contient
   un SubPlan corrigerait Q17 et Q20 et donnerait **9 sur 12**, au niveau de l'objectif. Elle a été trouvée en lisant
   le jeu de test et ne peut pas être validée sur D1, qui ne contient aucun SubPlan : **l'appliquer et annoncer 9 sur 12
   serait un réglage sur le test** [`docs/t16-analyse-erreurs.md`, section 6].
4. **Signal SubPlan dans l'API (T11).** Ajouté après les mesures de T15 sur Q17 et Q20 [PR #52, #54]. Il ne change aucun
   chiffre ; il remplace une estimation fausse par « estimation non fiable ».
5. **Tolérance du contrôle des plans rejoués (T9).** Le contrôle bloquant (coût du plan rejoué contre `cost_before` de
   D2) avait d'abord une tolérance **absolue de 0,01 sur le coût** (et non 0,01 %). Il a échoué sur **1 232 requêtes sur
   2 808** [PR #50, commentaire du 4 décembre consigné après coup]. Après avoir vu ces échecs, le binôme a retenu une
   tolérance **relative de 0,5 %**, avec un contrôle toujours bloquant ; le code a été commité directement avec 0,5 %
   [même commentaire ; docstring de `scripts/build_d2_features.py`]. Cause probable : `reltuples` de `customer`, `part`
   et `partsupp` est passé au nombre exact de lignes, très probablement par les `CREATE INDEX` de T8 (hypothèse non
   prouvée). Écart maximal : 0,08 % à SF 0,1 et 0,458 % à SF 1 ; 0 requête au-delà de la tolérance
   [`results/d2_features_check.json` ; PR #50].
6. **Choix fait sur les données d'entraînement seulement** (signalé pour être complet) : la liste des caractéristiques
   de T6 a été ajustée en regardant les 24 gabarits d'entraînement, jamais les 6 gabarits de test [PR #48].

### 7.3 Analyse des erreurs

Trois types d'échecs, détaillés ci-dessous : classement des index (M2), cause sur les requêtes réelles (agent), temps
sur les plans normaux (M3).

#### Échec 1 : M2 ne classe pas mieux qu'une règle simple

- Top-1 de **0,388** sur les gabarits mis de côté, pour un objectif de 0,70. **La règle de DBA, sans apprentissage,
  fait mieux : 0,420.** Le hasard donne 0,266 [`results/m2_metrics.json` : `objectif_L1`].
- Spearman global **0,590** pour 0,7 visé ; **R² de 0,02** et erreur absolue moyenne de 15,2 points : la valeur du gain
  est mal prédite [`results/m2_metrics.json` : `gabarits_mis_de_cote.m2`].
- **M2 généralise mal** : top-1 de 0,691 en validation croisée, de 0,388 sur des gabarits nouveaux [même fichier,
  `validation_croisee.m2`].
- Exemple commenté, **Q20** : les 3 candidats préférés de M2 ont un gain HypoPG de 0 % et l'index attendu
  `lineitem (l_partkey)`, absent de ce top 3, n'est jamais vérifié ni proposé [`results/real_gains.json` : `q20`].
  Même chose sur **Q18** : les 3 candidats de M2 ont un gain nul [PR #53].
- Ce qui reste utile : un candidat à plus de 20 % figure dans le top 3 de M2 pour 100 % des 460 requêtes concernées,
  contre 90,2 % pour 3 candidats tirés au hasard [PR #50] ; et la vérification HypoPG empêche de proposer un index
  inutile. **Elle n'empêche pas d'oublier le bon index.**

#### Échec 2 : l'agent ne trouve la cause que dans 7 cas lents sur 12

- **7 sur 12**, pour 9 visés ; sans Q18, 7 sur 11 [`results/metrics.json` : `agent.cause_cas_lents`].
- **Fréquence par origine : requêtes écrites par nous (h01 à h09) 7 sur 9 ; requêtes TPC-H réelles (Q17, Q18, Q20) 0
  sur 3** [`docs/t16-analyse-erreurs.md`, section 5]. Les trois sont prédites `jointure_inadaptee` avec une confiance de
  0,97 à 1,00 : **la confiance de M1 ne sert pas d'alarme**.
- Causes analysées en T16 [`docs/t16-analyse-erreurs.md`] :
  - surprédiction de `jointure_inadaptee` (42 des 52 erreurs de M1 sur les gabarits mis de côté), liée à
    `est_n_seq_scan`, un compteur de forme du plan, et au fait que les 4 gabarits d'entraînement de cette classe sont
    tous des jointures de deux tables ;
  - exemple commenté, **Q17** : aucun plan de D1 ne contient de SubPlan (`est_has_subplan` d'importance nulle) : Q17
    et Q20 sont hors domaine ; M1 répond `jointure_inadaptee` (0,97) alors que les règles disent `index_manquant`, et
    l'index proposé `lineitem (l_partkey, l_quantity)` a un gain réel de 100,0 % [`results/t14_cas.json`] ;
  - exemple commenté, **h06 et h07** (prédicats corrélés) : prédits `index_manquant` au lieu de
    `mauvaise_estimation` ; une erreur d'estimation par corrélation n'existe pas dans D1.
- **Les règles de T4, affichées en second avis, trouvent 9 sur 12** [`results/metrics.json` :
  `agent.cause_cas_lents.regles_T4_second_avis`]. Nous ne les avons pas mises en priorité (7.2, décision 3).
- L'index attendu est proposé dans 3 cas sur 4 (Q17, Q18, h01 ; pas Q20) [même clé, `index_attendu_propose`].
- Sur les 12 cas sains, la cause `saine` n'est donnée que 4 fois [`results/metrics.json` : `agent.cas_sains`].

#### Échec 3 : M3 sur les plans normaux

L'objectif de L1 est atteint sur les gabarits mis de côté, mais ces plans viennent de sessions volontairement dégradées
(défauts introduits, `work_mem` modifié). Sur les plans **normaux** des requêtes de `queries.jsonl` (réglages du serveur,
`work_mem` de 4 MB) [`results/m3_workload_check.json` : `resume`] :

| 45 requêtes mesurées | R² | SF 0,1 | SF 1 | Erreur rel. médiane | Facteur 2 | Couverture |
|---|---|---|---|---|---|---|
| M3 | 0,564 | 0,284 | 0,308 | 34,7 % | 57,8 % | 75,6 % |
| Coût → temps | 0,393 | 0,247 | −0,469 | 49,9 % | 51,1 % | – |

- **Sous-estimation systématique : 39 requêtes sur 45**, rapport prédit / réel médian de 0,65 [même fichier,
  `requetes`, et PR #52].
- Exemples : **Q17 à SF 0,1** : 16,6 s mesurées, 1,2 s prédites ; **Q20 à SF 0,1** : délai de 60 s dépassé, 7,2 s
  prédites [PR #52]. Ce sont des sous-requêtes corrélées, jamais vues dans D1.
- Sur les 12 cas sains de T14 : erreur relative médiane de 51,6 %, 9 sous-estimations sur 12
  [`results/metrics.json` : `f3_cas_sains`].
- Réponse apportée (en T11, après les mesures de T15) : l'API marque `fiable: false` quand le plan contient un SubPlan
  [PR #54].

---

## 8. Sécurité, risques et éthique

*Rédaction : Amine Bouifalane (proposition : T1, rôle `readonly_user`, PR #8)*

**Table 6 : risques déclarés en semaine 1 et parades** [L1, 1.8 ; L2, 2.2 et 2.4 ; L4, 4.3 et 4.4]

| Risque | Parade mise en place | Testée ? |
|---|---|---|
| L'agent modifie la base | Rôle `readonly_user` (lecture seule par défaut, aucun droit de création) ; l'API refuse tout autre rôle ; `hypopg_reset()` en `finally` | **Oui** : 13 tests de T1 ; 0 modification mesurée sur le jeu de test (`agent.modifications_de_structure`) |
| Fuite de données entre plans d'un même gabarit | `GroupKFold` par gabarit, 6 gabarits mis de côté | **Oui** : `test_split_holdout`, `test_search_never_sees_holdout` (`tests/test_train_m1.py`, idem pour M2 et M3) ; écart validation croisée / test visible pour M2 (7.3) |
| Fuite `act_*` dans M1-est, M2, M3 | Séparation `est_*` / `act_*`, contrôle au chargement de M3 | **Oui** : `test_pas_de_fuite_entre_est_et_act`, `test_no_leak_act_values_change_nothing` |
| Biais des défauts synthétiques | Jeu de test de 24 cas hors gabarits, requêtes TPC-H réelles | **Oui**, et le risque s'est réalisé : 0 sur 3 sur les requêtes réelles (7.3) |
| Retard de la génération des données (T5, T8) | Repli de L4 (4.3) : 4 classes, 1 500 plans, SF 0,1 | **Non** : repli non déclenché, D1 complet |
| Base de repli si TPC-H échoue | Pagila (L2, 2.4) | **Non** : non nécessaire |
| Requêtes normalisées (`$1`) non exécutables | Exemplaires de `queries.jsonl` ; sinon `EXPLAIN (GENERIC_PLAN)` et M1-est | **Oui** : `tests/test_agent.py`, `tests/test_features.py` |
| Requêtes trop longues (Q17, Q20 > 180 s à SF 1) | `statement_timeout` de 120 s ; cas évalués à SF 0,1 ; signal SubPlan | **Oui** : cas q17 et q20 du jeu de test |
| Pollution de `pg_stat_statements` par nos sessions | `SET pg_stat_statements.track = 'none'` dans les sessions de service et de test ; rôle lu sans requête | **Oui** : tests de T2 et T3 (PR #35) ; issue #45 ouverte (le `SET` lui-même est compté) |
| `queryid` changés par un rechargement | Relancer `run_workload.py` après `load_tpch.py` | **Oui** : `test_queryid_a_jour` |
| Perte de `pg_stat_statements` après un arrêt brutal | `docker compose stop` (README) ; vérification avant démo | **Non** (procédure ; `scripts/check_demo.py` vérifie avant la démo que Q18 figure dans E1, sans test automatique de la perte) |
| Temps dépendants de la machine | Une seule machine, signalée avec les résultats | **Non** (limite documentée) |
| PR empilée fermée (incident #31) | PR toujours basées sur `main` | **Non** (règle de travail) |
| Secret dans les images ou le dépôt | `.env` ignoré, `.env.example` sans secret réel ; contrôle dans la CI | **Oui** : job « images api et ui » |

### 8.1 Garde-fous sur les actions de l'agent

- **Liste blanche par les droits** : l'agent n'a que des droits de lecture (`pg_read_all_data`, `pg_read_all_stats`),
  transactions en lecture seule par défaut, aucun droit `CREATE` ; vérifié par 13 tests.
- **Entrées contrôlées** : `/estimate` n'accepte qu'une seule instruction `SELECT`, contrôlée par sqlglot avant tout
  appel à la base ; `EXPLAIN` seul, jamais exécuté.
- **Validation humaine** : l'agent propose un script `CREATE INDEX` ; l'utilisateur seul décide de l'appliquer
  (« à appliquer par un humain »).
- **Contrôle avant / après** : `scripts/run_agent.py` et `eval.py` comparent `pg_class` et `pg_stat_statements` avant et
  après chaque passage (7.1).

### 8.2 Gestion des secrets et des données personnelles

- `.env` n'est jamais versionné ; `.env.example` ne contient que des mots de passe de développement d'une base jetable ;
  la CI vérifie qu'aucun secret ne se trouve dans les images.
- Ports publiés sur `127.0.0.1` seulement.
- Aucune donnée personnelle : TPC-H est synthétique.

### 8.3 Limites et usages à éviter

- Ne pas appliquer un index proposé en production sans le relire : le gain est un **coût estimé** (L1, 1.8), le gain
  réel n'a été mesuré que sur 4 cas, sur une seule machine.
- Ne pas faire confiance à la confiance de M1 sur des requêtes hors domaine (SubPlan) : 0,97 à 1,00 sur Q17, Q18, Q20,
  toutes fausses.
- Pas d'authentification : l'API et l'interface ne doivent pas être exposées hors du poste [PR #54 ; L1, 1.6].

---

## 9. Gestion de projet

*Rédaction : Wissal Faquih (proposition : coordinatrice, L4, PR #38, #39, #41)*

### 9.1 Planning prévu et réel

**Table 7 : planning**

| Semaine | Jalon prévu (modèle du cours ; L4, 4.2) | Réalisé | Écart |
|---|---|---|---|
| 1 | Dossier de lancement, prototype en script (L4 : dossier, base chargée, prototype) | L1 à L4, T1 à T4 (PR #1 à #42), étiquette `semaine1-remis` | Aucun sur le contenu ; T2 et T3 fusionnées le 1er décembre, L2, L4 et T4 le 2 décembre |
| 2 | Agent exposé par l'API, premiers tests (L4 : D1, D2, M1, M1-est, M2) | T5, T8, T6, T7, T9 du 2 au 3 décembre (PR #46 à #50) | Calendrier comprimé ; objectif de M2 manqué |
| 3 | MVP complet, Docker et CI (L4 : agent, API, interface, Docker, CI, jeu de test) | T10 à T14 le 4 décembre (PR #53 à #57) ; T15 faite avant T11, dont elle est devenue une dépendance | Calendrier comprimé ; objectif de l'agent sur la cause manqué |
| 4 | Évaluation, gel du code, soutenance (L4 : F3, résultats, code gelé) | T15 (3 décembre), T16, T17, T18 le 4 décembre (PR #52, #58, #59, #60) ; ce rapport (T18 bis) | `v1.0` posée après la fusion de ce rapport ; soutenance à venir |

- **La semaine 1 a été réalisée et remise normalement** : livrables L1 à L4, tâches T1 à T4, étiquette
  `semaine1-remis` [`docs/semaine1/README.md`].
- **Les semaines 2 à 4 de L4 (T5 à T18) ont été réalisées du 2 au 4 décembre 2026**, avec le périmètre complet et sans
  repli. Première fusion : PR #46 (T5), le 2 décembre au soir ; dernière tâche mesurée : PR #58 (T16), le 4 décembre.
- **Responsables** : chaque tâche a été faite par la personne prévue dans L4 (4.1) ; les auteurs des PR #46 à #60 le
  confirment. Le calendrier, en revanche, n'a pas suivi L4 :
  - L4 prévoyait 12 jours par membre ; plusieurs tâches d'un jour ont été faites avec des budgets de 1 h 30 à 3 h,
    fixés dans les plans (et non des durées mesurées) : T16 1 h 30 [PR #58], T13 2 h [PR #56], T11 3 h [PR #54]. Ces
    budgets expliquent ce qui a été laissé de côté (chaque PR le liste) ;
  - T15 (prévue en semaine 4) a été faite avant T11 (semaine 3), dont elle est devenue une dépendance [PR #54] ;
  - T17 (démonstration, issue #18), encore ouverte lors de la première version de ce rapport, a été fusionnée en
    dernier (PR #60) ; **l'étiquette `v1.0` sera posée après la fusion de ce
    rapport**.

### 9.2 Contributions

**Table 8 : contributions** (d'après L4, 4.1 et les auteurs des PR ; chaque membre relit et valide sa propre ligne)

| Membre | Fonctionnalités et parties réalisées | Sections du rapport | Part (%) |
|---|---|---|---|
| Amine Bouifalane | T1 base et `readonly_user` (PR #8), L1 (PR #9), L3 (PR #19, #33), T4 prototype et règles (PR #34), T6 caractéristiques (PR #48), T7 M1 et M1-est (PR #49), T9 M2 (PR #50), T10 agent (PR #53), T12 interface (PR #55), T16 gains réels et analyse des erreurs (PR #58), T17 démonstration (PR #60) ; relecture des PR de Wissal | 1, 2, 4, 5.1, 5.3, 7.3, 8 | [à compléter et valider par Amine] |
| Wissal Faquih | Mise en place du dépôt (PR #1 à #6), T2 TPC-H (PR #30, #35), T3 charge (PR #31, #42), L2 (PR #32), L4 (PR #38), coordination (PR #39, #41), T5 D1 (PR #46), T8 D2 (PR #47), T15 M3 (PR #52), T11 API (PR #54), T13 Docker et CI (PR #56), T14 jeu de test et `eval.py` (PR #57), T18 rapport, README, fiches (PR #59, ce rapport) ; relecture des PR d'Amine | 3, 5.2, 6, 7.1, 7.2, 9, 10, annexes | [à compléter et valider par Wissal] |

Les « Rédaction : » en tête de section sont une proposition faite d'après le responsable de chaque tâche dans
l'historique Git ; le binôme les corrige à la relecture.

### 9.3 Difficultés rencontrées

- **Calendrier** : semaines 2 à 4 réalisées en 3 jours (9.1). Résolu par des budgets fixés dans chaque plan et une
  liste explicite de ce qui était laissé de côté, sans réduire le périmètre de L4.
- **Décisions prises après avoir vu des données** (règle Q18, cause attendue de Q18, tolérance de T9, signal SubPlan) :
  signalées, garde-fous et sha256 décrits en 7.2.
- **Identités Git partagées sur un seul poste** : les deux comptes sont connectés dans `gh` ; bascule et vérification
  explicites avant chaque commit [`docs/fiche-suivi-S1.md`].
- **Pollution de `pg_stat_statements`** par nos `EXPLAIN` et nos tests : sessions de service en `track = 'none'`
  (PR #31, #35) ; l'agent exclut ses propres `EXPLAIN`.
- **Perte des statistiques après un arrêt brutal** : charge relancée ; arrêt par `docker compose stop` désormais.
- **PR empilée fermée par erreur** (#31) : rouverte et redirigée vers `main`.
- **Exemple d'index faux dans la maquette** : `lineitem (l_orderkey)` double la clé primaire ; mesure HypoPG puis
  correction (PR #33).
- **Mémoire de la VM Docker** : `/recommend` lent dans le conteneur (2.3, écart 8) ; démonstration possible avec l'API
  hors Docker.

---

## 10. Conclusion et perspectives

*Rédaction : Wissal Faquih (proposition : T18)*

### 10.1 Bilan

Les trois fonctionnalités prévues sont livrées, sans LLM, avec le périmètre complet de L4 (D1 de 3 388 plans, D2 de
20 700 paires, 4 modèles, agent, API, interface, Docker, CI). 4 objectifs de L1 sur 6 sont atteints : M1 (0,933), M3
(0,793 ; 28,7 %), gain réel médian (91,8 % sur 4 cas) et zéro modification de la base. Deux sont manqués et analysés :
M2 (top-1 0,388, sous la règle simple à 0,420) et la cause donnée par l'agent (7 sur 12, 0 sur 3 sur les requêtes
TPC-H réelles).

### 10.2 Limites

1. **Défauts synthétiques** : les défauts de D1 sont introduits volontairement et contrôlés par des signaux du plan ;
   le F1 de 0,933 mesure la généralisation à d'autres gabarits **du même générateur**, pas à des requêtes réelles
   (0 sur 3) [L1, 1.8 ; `docs/t16-analyse-erreurs.md`, section 5].
2. **Jeu de test petit et en partie écrit par nous** : 12 cas lents, dont 9 écrits à la main, probablement plus faciles
   que des requêtes réelles [`results/metrics.json` : `avertissement`]. Il est désormais connu : toute nouvelle version
   demande un nouveau jeu de test.
3. **Hors domaine** : aucun SubPlan dans D1 ; aucun temps au-delà de 9,9 s pour M3 [PR #52].
4. **Gain mesuré** : coût estimé par l'optimiseur pour M2 et HypoPG (L1, 1.8) ; temps réel bruité d'un passage à
   l'autre [PR #47] ; gain réel sur 4 cas, en cache chaud, sur une seule machine, dont Q18 contaminé et 2 requêtes
   écrites par nous [PR #58].
5. **Une seule machine** : les temps de M3 ne se transposent pas à un autre serveur [L1, 1.8].
6. **Exploitation** : `/recommend` est synchrone (jusqu'à 120 s, délai du rôle) ; pas d'authentification ;
   `pg_stat_statements` est effacé par un arrêt brutal du conteneur [PR #54 ; L4, 4.4].
7. **Issues ouvertes** : #43 (`orders_skew` dans `tpch_schema.sql`), #45 (`SET ... track = 'none'` lui-même compté),
   #51 (`reltuples` et `relpages` non contrôlés par `generate_d2.py`).

### 10.3 Perspectives

Par priorité :

1. **M2** : un modèle de classement par requête (LightGBM LambdaRank) plutôt qu'une régression, et des variables
   propres au candidat plutôt qu'à la requête [PR #50].
2. **D1** : ajouter des gabarits de jointure dont le défaut n'est pas la jointure (comme t23), des plans avec SubPlan
   et des erreurs d'estimation par corrélation ; remplacer les compteurs bruts (`est_n_seq_scan`) par des parts de coût
   [`docs/t16-analyse-erreurs.md`, section 7].
3. **Combinaison modèle / règles** : évaluer la priorité aux règles hors domaine sur un **nouveau** jeu de requêtes
   réelles, étiquetées avant tout passage.
4. **M3** : entraîner aussi sur des plans aux réglages normaux du serveur et sur des requêtes de plus de 10 s.
5. **Infrastructure** : TPC-H en CI (ou un sous-ensemble versionné), exécution asynchrone de `/recommend`, plus de
   mémoire pour la VM Docker ; suivi des expériences avec MLflow (issue #61) quand les entraînements seront plus
   nombreux.

---

## Références

**Jeu de données et outils**

| Référence | Licence / version | Consultation |
|---|---|---|
| TPC-H et `dbgen` 2.14.0, Transaction Processing Performance Council, EULA 2.2 : <https://www.tpc.org/TPC_Documents_Current_Versions/txt/eula.txt> ; dépôt <https://github.com/electrum/tpch-dbgen> (compilé par `tools/dbgen/Dockerfile`) | EULA du TPC 2.2 [L2, 2.6] | Semaine 1, date non consignée dans L2 [L2, 2.6] |
| Pagila (repli non utilisé) : <https://github.com/devrimgunduz/pagila> | Licence PostgreSQL | 1er décembre 2026 [L2, 2.4] |
| PostgreSQL 16, `pg_stat_statements`, HypoPG | Licence PostgreSQL | – |
| Bibliothèques Python (versions figées dans `requirements.txt`) : FastAPI 0.115.0, Streamlit 1.39.0, LangGraph 0.2.39, psycopg 3.2.3, sqlglot 25.27.0, scikit-learn 1.5.2, LightGBM 4.5.0 ; pytest-cov 7.1.0 (couverture) | – | – |

**Sources internes du rapport**

| Fichier ou PR | Contenu |
|---|---|
| `results/metrics.json` | Indicateurs de L1 (T14, complété par T16) |
| `results/m1_metrics.json`, `m2_metrics.json`, `m3_metrics.json` | Métriques d'entraînement et des gabarits mis de côté (T7, T9, T15) |
| `results/m1_cv_search.csv` | Grille de recherche de M1 et M1-est (Random Forest contre LightGBM) |
| `results/m3_workload_check.json` | M3 sur les plans normaux (T15) |
| `results/d2_confirmation.json`, `results/d2_features_check.json` | 50 confirmations réelles de D2 (T8) ; contrôle des plans rejoués (T9) |
| `results/real_gains.json`, `real_gains.csv` | Gains réels des index proposés (T16) |
| `results/t10_q18.json`, `t14_cas.json` | Q18 par l'agent (T10) ; détail des 24 cas (T14) |
| `results/coverage.txt` | Nombre de tests et couverture (mesurés pour ce rapport) |
| `data/workload/pg_stat_statements.csv` | Export de T3 (part du temps de Q18) |
| `docs/t10-combinaison.md`, `docs/t16-analyse-erreurs.md`, `docs/t9-regle-reference.md` | Décisions de l'agent, analyse des erreurs, règle de référence de M2 |
| `docs/models/` | Fiches des modèles M1, M1-est, M2, M3 |
| `docs/semaine1/` (L1 à L4), `docs/fiche-suivi-S1.md` | Livrables et suivi de la semaine 1 |
| PR #46 à #60 | T5, T8, T6, T7, T9, T15, T10, T11, T12, T13, T14, T16, T18, T17 |
| Issue #61 | Tentative MLflow abandonnée (6.4) |

---

## Annexe A — Installation et reproduction

*Rédaction : Wissal Faquih*

Prérequis : Docker Desktop (ou Docker Engine) avec Docker Compose, Python 3.12, Bash (Git Bash sous Windows), Git.
Sous Windows, gardez `127.0.0.1` et non `localhost` dans `DB_URL` (environ 2 s perdues
par connexion, PR #54).

```bash
# 1. Cloner et configurer
git clone https://github.com/aminebouifalane/AI-DEV-PROJET.git && cd AI-DEV-PROJET
git checkout v1.0
cp .env.example .env

# 2. Démarrer la base seule (construction de l'image db/) et attendre (healthy)
docker compose up -d --build db
docker compose ps

# 3. Environnement Python
python -m venv .venv
source .venv/Scripts/activate     # Linux / macOS : source .venv/bin/activate
pip install -r requirements.txt

# 4. Générer TPC-H SF 0,1 et SF 1 : dbgen 2.14.0 dans Docker, empreintes SHA-256 contrôlées
#    (environ 1,1 Go, 1 à 3 min de génération d'après le script, plus la construction de l'image dbgen)
bash scripts/generate_tpch.sh

# 5. Charger les deux bases (environ 3 min pour tpch d'après la PR #30)
python scripts/load_tpch.py

# 6. Remplir pg_stat_statements avec la charge de référence (environ 20 min)
python scripts/run_workload.py

# 7. Lancer l'API et l'interface
docker compose up -d --build
# API : http://127.0.0.1:8000/docs · interface : http://127.0.0.1:8501

# 8. Vérifier
ruff check . && ruff format --check .
REQUIRE_DB=1 REQUIRE_TPCH=1 python -m pytest -q     # 478 tests, environ 3 min 20 s
python eval.py                                      # jeu de test de 24 cas (environ 3 à 4 min)

# 9. Arrêter proprement (sinon pg_stat_statements est effacé et l'étape 6 est à refaire)
docker compose stop
```

- Ne relancez pas `load_tpch.py` sans raison : il change les OID, donc tous les `queryid`, et oblige à relancer
  `run_workload.py`.
- Les modèles (`models/*.joblib`) sont versionnés : aucun entraînement n'est nécessaire. Pour tout régénérer :
  `scripts/generate_d1.py`, `generate_d2.py`, `build_features.py`, `build_d2_features.py`, `train_m1.py`,
  `train_m2.py`, `train_m3.py` (durées dans les PR #46 à #52).
- Les durées ci-dessus viennent de nos exécutions sur une seule machine ; elles dépendent du poste.

---

## Annexe B — Prompts

Sans objet : l'agent n'utilise aucun LLM ni modèle pré-entraîné (contrainte de l'enseignant). Les explications viennent
de gabarits de texte déterministes (`src/agent/explain.py`).

---

## Annexe C — Extrait du jeu de test

10 cas représentatifs des 24 de `tests/eval/cases.yaml` ; réponses obtenues dans `results/t14_cas.json` (passage unique
de T14). Gains : HypoPG, en coût estimé.

| Cas | Base | Réponse attendue (cause ; index) | Réponse obtenue (cause, confiance ; index proposés) | Correct |
|---|---|---|---|---|
| q17 (TPC-H) | `tpch_sf01` | `index_manquant` ; `lineitem (l_partkey)` | `jointure_inadaptee` 0,97, hors domaine (SubPlan), règles : `index_manquant` ; `lineitem (l_partkey, l_quantity)` 99,2 %, `lineitem (l_quantity, l_partkey)` 25,8 % | Cause non, index oui |
| q20 (TPC-H) | `tpch_sf01` | `index_manquant` ; `lineitem (l_partkey)` | `jointure_inadaptee` 1,00, hors domaine (SubPlan) ; aucun index proposé | Non |
| q18 (TPC-H) | `tpch` | `index_manquant` ; `lineitem (l_orderkey, l_quantity)` | `jointure_inadaptee` 0,98 ; `lineitem (l_orderkey, l_quantity)` 43,9 % | Cause non, index oui |
| h01 | `tpch` | `index_manquant` ; `orders (o_clerk)` | `index_manquant` 1,00 ; `orders (o_clerk)` 86,0 %, `orders (o_clerk, o_orderdate)` 85,9 % | Oui |
| h02 | `tpch` | `tri_disque` ; aucun | `tri_disque` 1,00 ; aucun | Oui |
| h04 | `tpch_sf01` | `jointure_inadaptee` ; aucun | `jointure_inadaptee` 1,00 ; `customer (c_nationkey)` 71,2 % et 2 autres | Oui (index en plus, gain réel mesuré en T16) |
| h06 | `tpch` | `mauvaise_estimation` ; aucun | `index_manquant` 0,91 ; aucun | Non |
| h08 | `tpch` | `fonction_colonne` ; aucun | `fonction_colonne` 1,00 ; aucun | Oui |
| q19s1 (TPC-H, sain) | `tpch` | `saine` ; aucun | `jointure_inadaptee` 0,99 ; `lineitem (l_partkey, l_shipmode)` 92,6 % et 2 autres | Non (étiquette « saine » trop optimiste, 7.1) |
| h10 (sain) | `tpch` | `saine` ; aucun | `saine` 1,00 ; aucun | Oui |

---

## Annexe D — Déclaration d'utilisation d'outils d'IA générative

**Aucun outil d'IA générative n'est utilisé par l'agent livré** : aucune décision de l'agent ne dépend d'un modèle de
langage, et aucun n'est appelé à l'exécution. La contrainte « sans LLM » porte sur l'agent, pas sur l'outillage de
développement, déclaré ci-dessous.

**Table 9 : outils d'IA utilisés**

| Outil | Usage | Vérification effectuée |
|---|---|---|
| Claude Code (assistant de programmation d'Anthropic) | Écriture du code (scripts, `src/`, tests, CI, Dockerfiles) et des documents (livrables, README, fiches des modèles, ce rapport), sous notre supervision. Pour chaque tâche, un plan court était proposé puis validé par le membre responsable avant toute ligne de code | Relecture de chaque PR par l'autre membre (12 PR des semaines 2 à 4, #46 à #58, le numéro 51 étant une issue : approbation et fusion par l'autre membre) ; `ruff`, `pytest` avec base et TPC-H et CI verts avant chaque PR ; chaque chiffre des documents confronté à un fichier versionné ou à une PR ; graines fixes et deux entraînements identiques ; jeu de test et décisions figés par sha256 avant mesure |
| Un assistant conversationnel (relecteur technique) | Discussion des plans et des résultats, relecture critique (choix de protocole, garde-fous contre le réglage sur le test, analyse des échecs) | Aucune suggestion reprise sans vérification par une mesure ou un test ; les décisions prises après avoir vu des données sont signalées (7.2) |

Ce qui a été vérifié à la main par le binôme : les plans de chaque tâche avant le code, les chiffres du rapport contre
leurs fichiers sources, le comportement de l'agent sur Q18 et sur le jeu de test, la lecture seule (13 tests de T1,
contrôle avant / après), et les résultats des modèles sur les gabarits mis de côté.
