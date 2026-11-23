# Livrable 1 : descriptif du projet (mis à jour)

**Projet n° 11 : Agent de gestion de base de données**
Rédacteur : Amine Bouifalane (`@aminebouifalane`) · Relecteur : Wissal Faquih (`@wissalfaquih-dotcom`)
Version 2 · 23 novembre 2026

> **Changement par rapport à la version 1 :** le projet n'utilise plus de modèle de langage pré-entraîné (Qwen / Ollama). Toutes les décisions de l'agent reposent sur **trois modèles de machine learning que nous entraînons nous-mêmes** (M1, M2, M3) sur des données que nous générons. La génération de SQL à partir du langage naturel, qui exigeait un LLM, est retirée et remplacée par la prédiction du temps d'exécution (F3).

---

## 1.1 Contexte et problème

Dans une équipe de développement, les lenteurs d'une application viennent souvent de quelques requêtes SQL mal écrites ou privées d'index. Aujourd'hui, le développeur ou le DBA doit :

1. repérer ces requêtes à la main dans `pg_stat_statements` ;
2. lancer `EXPLAIN ANALYZE` et lire un plan d'exécution parfois long de plusieurs centaines de lignes ;
3. deviner quel index créer, puis le tester.

Ce travail demande une expertise que peu de développeurs ont, et il est rarement fait avant qu'un incident se produise en production.

## 1.2 Objectif

Construire un agent qui repère automatiquement les requêtes SQL les plus coûteuses d'une base PostgreSQL, identifie la cause de leur lenteur grâce à un classifieur que nous avons entraîné, et propose l'index au meilleur gain prédit, **vérifié par un index hypothétique avant toute modification de la base**. L'agent propose ; il ne modifie jamais la base.

## 1.3 Utilisateurs cibles et scénarios d'usage

**Utilisateurs :** développeurs back-end et DBA juniors qui maintiennent une base PostgreSQL.

**Scénario principal (F1 puis F2)**

1. L'utilisateur ouvre l'interface. L'agent est connecté à la base avec le rôle `readonly_user`, qui ne peut ni écrire ni créer d'objet.
2. L'agent affiche les 10 requêtes les plus coûteuses de `pg_stat_statements` (temps total, temps moyen, nombre d'appels, part du temps total) et, pour chacune, la cause probable prédite par le modèle M1.
3. L'utilisateur clique sur une requête. L'agent exécute `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` sur un exemplaire concret de la requête (voir 1.8, point 1), extrait environ 25 caractéristiques du plan, et M1 donne la cause avec un score de confiance et les 3 caractéristiques qui ont le plus pesé. L'agent rédige le diagnostic en français à partir de gabarits remplis avec les chiffres du plan.
4. Si la cause relève d'un index, l'agent liste les index candidats, M2 prédit le gain de chacun, et les 3 meilleurs sont vérifiés par un index hypothétique (HypoPG, aucune écriture réelle) : coût estimé avant / après et gain en %. Seuls les index dont le gain vérifié dépasse 20 % sont proposés.
5. L'utilisateur copie le script `CREATE INDEX` proposé. Il reste seul à décider de l'appliquer.

**Scénario secondaire (F3)**

Avant de mettre une nouvelle requête en production, l'utilisateur la colle dans l'interface. L'agent obtient son plan estimé par `EXPLAIN` **sans l'exécuter** ; M3 estime son temps d'exécution et la variante M1-est (entraînée uniquement sur les caractéristiques disponibles sans exécution) signale un risque de lenteur et sa cause probable.

## 1.4 Fonctionnalités du MVP

Binôme : 3 fonctionnalités, dont 2 indispensables.

| N° | Fonctionnalité | Ce que l'utilisateur voit ou obtient | Priorité |
| :-- | :-- | :-- | :-- |
| F1 | Détection et diagnostic des requêtes lentes (modèle M1) | Le tableau des 10 requêtes les plus coûteuses ; pour chacune, la cause prédite parmi 6 classes (index manquant, tri sur disque, jointure inadaptée, mauvaise estimation des statistiques, fonction sur colonne filtrée, requête saine) avec un score de confiance, les 3 caractéristiques du plan qui ont le plus pesé, et une explication en français de 3 à 5 lignes. | Indispensable |
| F2 | Recommandation d'index par prédiction du gain (modèle M2) | Les index candidats classés par gain prédit ; les 3 meilleurs vérifiés par HypoPG (coût estimé avant / après, gain en %) ; un index n'est proposé que si le gain vérifié dépasse 20 % ; script `CREATE INDEX` prêt à copier. | Indispensable |
| F3 | Estimation du temps d'exécution avant exécution (modèle M3) | Pour une requête collée par l'utilisateur : temps estimé en ms avec une fourchette, et alerte avec la cause probable si la requête risque d'être lente, sans l'exécuter. | Souhaitable |

## 1.5 Services et composants techniques

| Service ou composant | Rôle dans le projet | Technologie choisie | Pourquoi ce choix |
| :-- | :-- | :-- | :-- |
| Modèle M1 (entraîné par nous) | Classer la cause de lenteur d'un plan parmi 6 classes | Random Forest puis LightGBM, sur environ 25 caractéristiques du plan `EXPLAIN ANALYZE` | Données tabulaires de taille moyenne : les arbres y sont performants, rapides sur CPU et interprétables (importance des caractéristiques). |
| Variante M1-est | Même classification pour une requête non exécutée (F3) | Même script que M1, entraîné sur les seules caractéristiques du plan estimé | Les caractéristiques mesurées (lignes réelles, tri sur disque, blocs lus) n'existent pas sans exécution. |
| Modèle M2 (entraîné par nous) | Prédire le gain d'un index candidat pour une requête | Régression LightGBM ; cible : gain de coût estimé mesuré avec HypoPG, en % | Le gain dépend de règles non linéaires (sélectivité, taille de table, part du coût) que les arbres captent bien ; HypoPG fournit des milliers d'exemples étiquetés en quelques minutes. |
| Modèle M3 (entraîné par nous) | Prédire le temps d'exécution à partir du plan estimé | Régression LightGBM sur le logarithme du temps, caractéristiques estimées uniquement | Le logarithme gère des temps de 1 ms à plusieurs dizaines de secondes ; les caractéristiques estimées sont les seules disponibles avant exécution. |
| Extraction des caractéristiques | Transformer un plan JSON en environ 25 valeurs chiffrées, en deux groupes : estimées et mesurées | `features.py` (Python), même code à l'entraînement et en production | Évite tout écart entre entraînement et production, et empêche M3 d'utiliser des valeurs connues seulement après exécution. |
| Pipeline d'entraînement | Générer les données, extraire, entraîner, évaluer, sauvegarder | `train_m1.py`, `train_m2.py`, `train_m3.py` ; modèles en `.joblib`, métriques en JSON | Entraînement reproductible en une commande (graine fixe), modèles légers chargés par l'API au démarrage. |
| Base de données | Base analysée et source des plans | PostgreSQL 16 avec `pg_stat_statements` et HypoPG (image Docker dédiée), base dérivée de TPC-H aux facteurs d'échelle 1 et 0,1 | `pg_stat_statements` donne le classement des requêtes ; HypoPG teste un index sans le créer. |
| Rôle `readonly_user` | Identité de l'agent dans la base | Rôle PostgreSQL avec `pg_read_all_data` et `pg_read_all_stats`, transactions en lecture seule par défaut, `statement_timeout` de 120 s, aucun droit de création | Garantit par les droits, et pas seulement par le code, que l'agent ne peut rien modifier ; vérifié par des tests automatiques. |
| Outils appelés par l'agent | Actions concrètes sur la base | `get_slow_queries`, `get_schema`, `run_explain`, `extract_features`, `list_index_candidates` (sqlglot), `test_hypothetical_index` (Python, psycopg 3) | Chaque outil fait une seule chose et se teste isolément ; aucun ne peut modifier la structure de la base. |
| Orchestration de l'agent | Enchaîner les étapes et choisir la branche selon la prédiction | LangGraph, utilisé comme graphe d'états sans LLM : détection → diagnostic M1 → candidats → gain M2 → vérification HypoPG → rapport | Graphe explicite, avec des branches selon la cause prédite, facile à tester et à expliquer. |
| Génération des explications | Rédiger le diagnostic en français | Gabarits de texte remplis avec la classe prédite, la confiance et les chiffres du plan | Aucun modèle de langage nécessaire ; texte déterministe et vérifiable. |
| API | Exposer l'agent | FastAPI : `/slow-queries`, `/analyze/{queryid}`, `/recommend/{queryid}`, `/estimate` | Imposé par le cadrage ; validation des entrées avec Pydantic et documentation OpenAPI automatique. |
| Interface | Écrans pour l'utilisateur | Streamlit (écrans E1, E2, E3 et page « Modèles ») | Interface en Python pur, rapide à construire pour un binôme. |
| Conteneurs et intégration continue | Déploiement et tests | Docker Compose (base + API + interface), GitHub Actions : ruff, pytest contre l'image de la base, test de non-régression de M1 (F1-score minimal) | Imposé par le cadrage ; l'environnement complet se lance en une commande et chaque pull request est vérifiée. |

## 1.6 Hors périmètre

- Utilisation d'un modèle de langage pré-entraîné (LLM) et génération de SQL à partir du langage naturel.
- Application automatique d'un index ou de toute modification de structure (`CREATE`, `ALTER`, `DROP`) : l'agent propose, l'humain applique.
- SGBD autres que PostgreSQL.
- Réglage des paramètres du serveur (`work_mem`, `shared_buffers`…), partitionnement, réplication.
- Réécriture automatique des requêtes : l'agent explique la cause (par exemple une fonction sur une colonne filtrée) mais ne propose que des index.
- Surveillance continue en production, alertes, authentification de l'interface.

## 1.7 Écart avec la fiche du catalogue

La fiche liste cinq fonctions :

- « Analyse les requêtes », « détecte les requêtes lentes » et « explique les problèmes de performance » forment **F1**, réalisée par un classifieur entraîné (M1).
- « Propose des index » devient **F2** : un modèle de régression (M2) classe les index candidats et HypoPG vérifie les meilleurs avant toute proposition, ce qui répond au point clé « prudence avant toute modification de structure ».
- « Génère des requêtes SQL » est **retirée** : elle exige un modèle de langage, que la consigne du cours (entraîner nos propres modèles) exclut en 4 semaines. Nous la remplaçons par **F3**, l'estimation du temps d'exécution (M3), qui réutilise les mêmes données.

Le projet est limité à PostgreSQL.

## 1.8 Choix de conception et limites connues

1. **Requêtes normalisées.** `pg_stat_statements` remplace les constantes par `$1`, `$2`… : son texte ne peut pas être exécuté tel quel par `EXPLAIN ANALYZE`. Le script de charge enregistre donc, pour chaque `queryid`, un exemplaire de la requête avec de vraies valeurs, que l'agent utilise. À défaut d'exemplaire, l'agent obtient le plan estimé avec `EXPLAIN (GENERIC_PLAN)` (PostgreSQL 16) et utilise M1-est.
2. **Gain d'un index.** HypoPG agit uniquement sur `EXPLAIN` sans `ANALYZE` : le gain affiché et appris par M2 est un **gain de coût estimé** par l'optimiseur, pas un gain de temps. Le gain de temps réel est mesuré à part, en créant réellement les index proposés sur les 12 cas lents du jeu de test.
3. **Pas de fuite d'information dans M3.** M3 et M1-est n'utilisent que des caractéristiques connues avant exécution ; celles qui ne sont mesurées qu'avec `ANALYZE` sont réservées à M1.
4. **Défauts synthétiques.** Les défauts de nos données d'entraînement sont introduits volontairement, donc plus nets que dans la réalité. L'évaluation se fait sur des gabarits jamais vus à l'entraînement et sur 24 cas écrits à la main hors gabarits (voir livrable 2).
5. **Temps dépendants de la machine.** M3 est entraîné et évalué sur la même machine ; ses résultats ne se transposent pas tels quels à un autre serveur.
6. **Lecture seule garantie à deux niveaux.** La session de l'agent est en lecture seule par défaut, et même si ce réglage est désactivé, ses droits l'empêchent de créer, modifier ou supprimer quoi que ce soit.

## 1.9 Indicateurs de réussite

| Élément | Indicateur | Objectif |
| :-- | :-- | :-- |
| M1 | F1-score macro sur les 6 gabarits mis de côté | ≥ 0,85 et supérieur à notre méthode à règles |
| M2 | Part des requêtes où le meilleur index prédit est le vrai meilleur | ≥ 70 % ; corrélation de Spearman ≥ 0,7 |
| M3 | R² sur le logarithme du temps ; erreur relative médiane | R² ≥ 0,7 ; erreur ≤ 50 % |
| Agent | Cause correcte sur les 12 cas lents du jeu de test | ≥ 9 sur 12 |
| Agent | Gain de temps réel médian après création des index proposés | ≥ 50 % |
| Agent | Modifications de structure exécutées par l'agent | 0 |

---

**Critères d'acceptation (vérifiés par la relectrice)**

- [ ] Le problème et l'utilisateur sont compréhensibles sans le catalogue.
- [ ] Le nombre de fonctionnalités correspond à la taille de l'équipe.
- [ ] Chaque fonctionnalité est démontrable (pas de formulation vague comme « améliorer »).
- [ ] Chaque composant technique a une justification d'une ligne.
- [ ] Le hors périmètre est rempli.
