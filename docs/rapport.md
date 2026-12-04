# Rapport final : projet n° 11, agent de gestion de base de données

Binôme : Amine Bouifalane (`@aminebouifalane`) et Wissal Faquih (`@wissalfaquih-dotcom`, coordinatrice).
Rédaction : Wissal Faquih (T18, issue #29) · Relecture : Amine Bouifalane · 4 décembre 2026.

> **Règle de ce rapport.** Chaque chiffre vient d'un fichier versionné du dépôt ou de la description d'une pull request
> fusionnée. Sa source est donnée entre crochets, par exemple [`results/metrics.json` : `modeles.M1`] ou [PR #49].
> Aucun chiffre n'a été recalculé pour ce rapport, à une exception signalée (section 5.1 : une part de temps calculée à
> partir d'un export versionné). Les livrables de la semaine 1 (`docs/semaine1/`, L1 à L4) sont figés : leurs erreurs
> sont corrigées ici (annexe A), pas dans les fichiers.
>
> Format et emplacement : ni L1, ni L4, ni l'issue #29 n'imposent de format, d'emplacement ni de longueur pour le
> rapport. Le Markdown dans `docs/rapport.md` est notre choix, cohérent avec le reste de la documentation.

---

## 1. Objectif et périmètre

L'agent repère les requêtes coûteuses d'une base PostgreSQL, explique la cause de leur lenteur et propose des index.
Il **propose mais ne modifie jamais la base** : il se connecte avec le rôle `readonly_user` [L1, 1.2 et 1.5].

| Fonction | Contenu | Priorité [L1, 1.4] | Livrée |
|---|---|---|---|
| F1 | Top des requêtes (`pg_stat_statements`), plan `EXPLAIN (ANALYZE, BUFFERS)`, cause parmi 6 classes par **M1** (ou **M1-est** sans exécution), explication en français par gabarits | Indispensable | Oui [PR #53, #54, #55] |
| F2 | Index candidats (sqlglot), gain prédit par **M2**, 3 meilleurs vérifiés par HypoPG, proposition seulement si le gain vérifié dépasse 20 % | Indispensable | Oui [PR #53] |
| F3 | Temps d'exécution estimé par **M3** à partir du plan `EXPLAIN`, sans exécution | Souhaitable | Oui [PR #52, #54] |

**Contrainte de l'enseignant : aucun LLM ni modèle pré-entraîné dans l'agent.** Les trois modèles (M1, M2, M3, plus la
variante M1-est) sont des LightGBM entraînés par nous ; LangGraph sert uniquement de graphe d'états ; les explications
sont des gabarits de texte [L1, 1.5].

Architecture livrée : base PostgreSQL 16 avec `pg_stat_statements` et HypoPG (Docker), agent LangGraph (`src/agent/`),
API FastAPI (`/slow-queries`, `/analyze/{queryid}`, `/recommend/{queryid}`, `/estimate`), interface Streamlit qui ne
parle qu'à l'API (E1, E2, E3, page « Modèles »), Docker Compose à 3 services, GitHub Actions [PR #53 à #56].

## 2. Méthode de travail et outils

- **Assistant de programmation.** Le code et les documents ont été écrits avec l'assistant Claude Code, sous notre
  supervision. Pour chaque tâche, un plan court était proposé puis validé par le membre responsable avant toute ligne
  de code.
- **Relecture croisée.** Chaque PR a été relue par l'autre membre du binôme, et testée soit localement, soit par la CI
  (la CI existe depuis T13, PR #56). Pour les 12 PR des semaines 2 à 4 (#46 à #58, le numéro 51 étant une issue), GitHub montre une approbation
  de l'autre membre et une fusion par lui [historique des PR].
- **Portée de la contrainte « sans LLM ».** Elle porte sur l'**agent livré** : aucune décision de l'agent ne dépend
  d'un modèle de langage, et aucun n'est appelé à l'exécution. Elle ne porte pas sur l'outillage de développement.
  Les plans et les résultats ont aussi été discutés avec un assistant conversationnel, qui a joué un rôle de relecteur
  technique.
- **Garde-fous contre le réglage sur le test**, appliqués à chaque étape :
  - 6 gabarits mis de côté (t05, t11, t14, t19, t21, t23), évalués une seule fois [PR #49, #50, #52] ;
  - règle de référence de M2 commitée avant tout calcul [`docs/t9-regle-reference.md`, PR #50] ;
  - décisions de l'agent écrites avant la mesure de Q18, avec leur sha256 [`docs/t10-combinaison.md`, section 5] ;
  - jeu de test de 24 cas commité seul avant le premier passage [PR #57, sha256 dans `results/metrics.json`] ;
  - définition du gain réel commitée seule avant la mesure [PR #58, commit 9ff217f].
- **Qualité.** `ruff check`, `ruff format --check` et `REQUIRE_DB=1 REQUIRE_TPCH=1 pytest` verts avant chaque PR ;
  graines fixes (42) ; deux entraînements de M1, M2 et M3 donnent des fichiers identiques [PR #49, #50, #52].

## 3. Données

### 3.1 Base

Base dérivée de TPC-H, générée par `dbgen` 2.14.0, aux facteurs d'échelle 0,1 (`tpch_sf01`) et 1 (`tpch`) ;
`lineitem` = 600 572 et 6 001 215 lignes ; clés primaires seules [L4, T2 ; PR #58 pour le contrôle par `count(*)`].

### 3.2 D1 : plans étiquetés (M1, M1-est, M3)

3 388 plans, 30 gabarits, 6 classes, aux deux échelles ; plan estimé et plan mesuré pour chaque requête [PR #46].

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
n'a pas été déclenché**. Une requête est gardée seulement si le défaut introduit est visible dans le plan ; taux de rejet
de 62,7 % pour `jointure_inadaptee` et de 52,0 % pour `mauvaise_estimation` [PR #46].

### 3.3 D2 : paires (requête, index candidat) (M2)

- **20 700 paires** sur 2 808 requêtes lentes de D1 ; 26,7 % ont un gain HypoPG supérieur à 20 %, 49 % un gain nul
  [PR #47].
- **50 confirmations réelles** (index créé, puis supprimé) : écart médian HypoPG / coût réel de 0,14 point, HypoPG /
  temps réel de 19,45 points ; accord sur la décision « > 20 % » de 94 % en coût et de 80 % en temps
  [`results/d2_confirmation.json` : `tous`]. L'échantillon est stratifié autour de 20 % et **non représentatif de D2**.
- **D1 et D2 ne viennent pas des mêmes plans** : D1 vient de plans volontairement dégradés (défauts introduits,
  `work_mem` modifié), alors que D2 (`cost_before`) et les variables de M2 viennent du plan normal, avec les réglages
  du serveur, rejoué en T9 [PR #50].

## 4. Résultats face aux objectifs de L1 (section 1.9)

Source unique : `results/metrics.json`, produit par `python eval.py` (T14) ; la ligne « gain réel » y est recopiée de
`results/real_gains.json` (T16).

| Élément | Indicateur | Objectif | Mesuré | Atteint | Source |
|---|---|---|---|---|---|
| M1 | F1 macro, 6 gabarits mis de côté | ≥ 0,85 et > règles | **0,933** (règles : 0,706) | ✅ | `modeles.M1` |
| M2 | Top-1 ; Spearman global | ≥ 0,70 ; ≥ 0,7 | **0,388 ; 0,590** | ❌ | `modeles.M2` |
| M3 | R² sur log du temps ; erreur relative médiane | ≥ 0,7 ; ≤ 50 % | **0,793 ; 28,7 %** | ✅ | `modeles.M3` |
| Agent | Cause correcte sur les 12 cas lents | ≥ 9 sur 12 | **7 sur 12** | ❌ | `agent.cause_cas_lents` |
| Agent | Gain de temps réel médian | ≥ 50 % | **91,8 %** (sur 4 cas) | ✅ | `agent.gain_temps_reel_median` |
| Agent | Modifications de structure | 0 | **0** | ✅ | `agent.modifications_de_structure` |

**Bilan : 4 objectifs atteints sur 6, 2 manqués (M2 et la cause donnée par l'agent).** Les réussites et les échecs
sont détaillés ci-dessous avec le même niveau de précision.

### 4.1 Réussites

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

### 4.2 Échec 1 : M2 ne classe pas mieux qu'une règle simple

- Top-1 de **0,388** sur les gabarits mis de côté, pour un objectif de 0,70. **La règle de DBA, sans apprentissage,
  fait mieux : 0,420.** Le hasard donne 0,266 [`results/m2_metrics.json` : `objectif_L1`].
- Spearman global **0,590** pour 0,7 visé ; **R² de 0,02** et erreur absolue moyenne de 15,2 points : la valeur du gain
  est mal prédite [`results/m2_metrics.json` : `gabarits_mis_de_cote.m2`].
- **M2 généralise mal** : top-1 de 0,691 en validation croisée, de 0,388 sur des gabarits nouveaux [même fichier,
  `validation_croisee.m2`].
- Conséquence visible sur **Q20** : les 3 candidats préférés de M2 ont un gain HypoPG de 0 % et l'index attendu
  `lineitem (l_partkey)`, absent de ce top 3, n'est jamais vérifié ni proposé [`results/real_gains.json` : `q20`].
  Même chose sur **Q18** : les 3 candidats de M2 ont un gain nul [PR #53].
- Ce qui reste utile : un candidat à plus de 20 % figure dans le top 3 de M2 pour 100 % des 460 requêtes concernées,
  contre 90,2 % pour 3 candidats tirés au hasard [PR #50] ; et la vérification HypoPG empêche de proposer un index
  inutile. **Elle n'empêche pas d'oublier le bon index.**

### 4.3 Échec 2 : l'agent ne trouve la cause que dans 7 cas lents sur 12

- **7 sur 12**, pour 9 visés ; sans Q18, 7 sur 11 [`results/metrics.json` : `agent.cause_cas_lents`].
- **Requêtes écrites par nous (h01 à h09) : 7 sur 9. Requêtes TPC-H réelles (Q17, Q18, Q20) : 0 sur 3**
  [`docs/t16-analyse-erreurs.md`, section 5]. Les trois sont prédites `jointure_inadaptee` avec une confiance de 0,97 à
  1,00 : **la confiance de M1 ne sert pas d'alarme**.
- Causes analysées en T16 [`docs/t16-analyse-erreurs.md`] :
  - surprédiction de `jointure_inadaptee` (42 des 52 erreurs de M1 sur les gabarits mis de côté), liée à
    `est_n_seq_scan`, un compteur de forme du plan, et au fait que les 4 gabarits d'entraînement de cette classe sont
    tous des jointures de deux tables ;
  - aucun plan de D1 ne contient de SubPlan (`est_has_subplan` d'importance nulle) : Q17 et Q20 sont hors domaine ;
  - h06 et h07 (prédicats corrélés) : une erreur d'estimation par corrélation n'existe pas dans D1.
- **Les règles de T4, affichées en second avis, trouvent 9 sur 12** [`results/metrics.json` :
  `agent.cause_cas_lents.regles_T4_second_avis`]. Nous ne les avons pas mises en priorité (voir 6.3).
- L'index attendu est proposé dans 3 cas sur 4 (Q17, Q18, h01 ; pas Q20) [même clé, `index_attendu_propose`].
- Sur les 12 cas sains, la cause `saine` n'est donnée que 4 fois [`results/metrics.json` : `agent.cas_sains`].

### 4.4 Échec 3 : M3 sur les plans normaux

L'objectif de L1 est atteint sur les gabarits mis de côté, mais ces plans viennent de sessions volontairement dégradées
(défauts introduits, `work_mem` modifié). Sur les plans **normaux** des requêtes de `queries.jsonl` (réglages du serveur,
`work_mem` de 4 MB) [`results/m3_workload_check.json` : `resume`] :

| 45 requêtes mesurées | R² | SF 0,1 | SF 1 | Erreur rel. médiane | Facteur 2 | Couverture |
|---|---|---|---|---|---|---|
| M3 | 0,564 | 0,284 | 0,308 | 34,7 % | 57,8 % | 75,6 % |
| Coût → temps | 0,393 | 0,247 | −0,469 | 49,9 % | 51,1 % | – |

- **Sous-estimation systématique : 39 requêtes sur 45**, rapport prédit / réel médian de 0,65 [même fichier,
  `requetes`, et PR #52].
- **Q17 à SF 0,1** : 16,6 s mesurées, 1,2 s prédites ; **Q20 à SF 0,1** : délai de 60 s dépassé, 7,2 s prédites
  [PR #52]. Ce sont des sous-requêtes corrélées, jamais vues dans D1.
- Sur les 12 cas sains de T14 : erreur relative médiane de 51,6 %, 9 sous-estimations sur 12
  [`results/metrics.json` : `f3_cas_sains`].
- Réponse apportée (en T11, après les mesures de T15) : l'API marque `fiable: false` quand le plan contient un SubPlan
  [PR #54].

## 5. Écarts entre la conception et la mesure

### 5.1 Q18 : valeurs illustratives de L3 contre valeurs mesurées

L3 annonçait des valeurs **illustratives** (avertissement de L3, ligne 9), sauf le gain et les coûts HypoPG, mesurés le
1er décembre (L3, ligne 211).

| Élément (L3, 3.3 et 3.4) | Annoncé dans L3 | Mesuré | Source |
|---|---|---|---|
| Part du temps total de Q18 (E1) | 38 % | 20,4 % du temps de `tpch` dans l'export de T3, 1re place | calcul sur `data/workload/pg_stat_statements.csv` (seul chiffre calculé pour ce rapport ; requêtes de plus de 180 s absentes de l'export) |
| Cause prédite | `index_manquant` (91 %) | `jointure_inadaptee` (0,981) | `results/t10_q18.json`, PR #53 |
| Classement de l'index par M2 | `lineitem (l_orderkey, l_quantity)` en 1er | hors du domaine de M2 ; s'il le voyait, 7e sur 17 (gain prédit 16,1) | `docs/t10-combinaison.md`, section 3 |
| Origine des candidats (L3, 3.1, étape 5) | `WHERE`, `JOIN`, `ORDER BY` | plus une famille « clé de `GROUP BY` + colonne agrégée » | PR #53 |
| Gain HypoPG | 43,9 % (672 564 → 377 519) | 43,9 % (672 597 → 377 554) | PR #53 ; écart de 0,01 % attribué aux `CREATE INDEX` de T8 (`reltuples`) |

### 5.2 Critère de T10 dans L4

Le critère (« pour Q18, l'agent renvoie l'index `lineitem (l_orderkey, l_quantity)` vérifié par HypoPG, gain > 20 % »)
est **atteint, mais uniquement grâce à une règle conçue après avoir vu Q18** (section 6.1). Tel qu'il était écrit, il
était incompatible avec la définition des candidats de L3 : le générateur de D2 ne produit pas cet index, car
`l_quantity` n'apparaît que dans `HAVING sum(l_quantity)` [PR #53]. Q18 montre que la chaîne fonctionne de bout en
bout ; il ne prouve ni la valeur de M2 ni celle de la règle.

### 5.3 Seuil d'alerte de F3 jamais atteint par M3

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

### 5.4 Calendrier et répartition des tâches

- **La semaine 1 a été réalisée et remise normalement** : livrables L1 à L4, tâches T1 à T4, étiquette
  `semaine1-remis` [`docs/semaine1/README.md`].
- **Les semaines 2 à 4 de L4 (T5 à T18) ont été réalisées du 2 au 4 décembre 2026**, avec le périmètre complet et sans
  repli. Première fusion : PR #46 (T5), le 2 décembre au soir ; dernière : PR #58 (T16), le 4 décembre.
- **Responsables** : chaque tâche a été faite par la personne prévue dans L4 (4.1) ; les auteurs des PR #46 à #58 le
  confirment. Le calendrier, en revanche, n'a pas suivi L4 :
  - L4 prévoyait 12 jours par membre ; plusieurs tâches d'un jour ont été faites avec des budgets de 1 h 30 à 3 h,
    fixés dans les plans (et non des durées mesurées) : T16 1 h 30 [PR #58], T13 2 h [PR #56], T11 3 h [PR #54]. Ces
    budgets expliquent ce qui a été laissé de
    côté (chaque PR le liste) ;
  - T15 (prévue en semaine 4) a été faite avant T11 (semaine 3), dont elle est devenue une dépendance [PR #54] ;
  - T17 (démonstration) est encore ouverte (#18) ; **l'étiquette `v1.0` sera posée après T17**, pas dans la PR de ce
    rapport.

### 5.5 Autres écarts

- **CI sans TPC-H** : TPC-H n'est pas versionnée et sa génération est trop longue. Les tests TPC-H, agent, API et
  interface avec base ne tournent qu'en local ; la non-régression de M1 en CI porte sur un échantillon de 120 plans qui
  mêle entraînement et test, et **n'est pas une évaluation** [PR #56].
- **Q20 classée par M1, pas par M1-est** : `cases.yaml` prévoyait un repli sur le plan estimé ; avec le délai par défaut
  du rôle, son `EXPLAIN ANALYZE` a abouti en 44,5 s. Le jeu de test étant figé, il n'a pas été corrigé [PR #57].
- **Gain réel sur 4 cas, pas 12** : L1 parle des « 12 cas lents » ; 8 n'ont reçu aucune proposition, donc aucun gain
  mesurable. La médiane porte sur 4 cas, selon une définition figée avant la mesure [PR #58].
- **Installation** : `docker compose up` lance les 3 services en 3 commandes, mais la base TPC-H doit être générée et
  chargée à part (trois commandes de plus, voir le README).
- **Mémoire de la VM Docker** (3,67 Go sur notre poste) : `/recommend` sur Q18 prend 97,7 s dans le conteneur contre
  15,3 s hors Docker [PR #56].

## 6. Décisions prises après avoir vu des données

Ces décisions sont signalées comme telles : les résultats qu'elles touchent ne peuvent pas servir à prouver leur
valeur.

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
   [même commentaire ; docstring de `scripts/build_d2_features.py`]. Cause probable : `reltuples` de `customer`, `part` et `partsupp` est passé au nombre
   exact de lignes, très probablement par les `CREATE INDEX` de T8 (hypothèse non prouvée). Écart maximal : 0,08 % à
   SF 0,1 et 0,458 % à SF 1 ; 0 requête au-delà de la tolérance [`results/d2_features_check.json` ; PR #50].
6. **Choix fait sur les données d'entraînement seulement** (signalé pour être complet) : la liste des caractéristiques
   de T6 a été ajustée en regardant les 24 gabarits d'entraînement, jamais les 6 gabarits de test [PR #48].

## 7. Limites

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

## 8. Pistes pour une version suivante

1. **M2** : un modèle de classement par requête (LightGBM LambdaRank) plutôt qu'une régression, et des variables
   propres au candidat plutôt qu'à la requête [PR #50].
2. **D1** : ajouter des gabarits de jointure dont le défaut n'est pas la jointure (comme t23), des plans avec SubPlan
   et des erreurs d'estimation par corrélation ; remplacer les compteurs bruts (`est_n_seq_scan`) par des parts de coût
   [`docs/t16-analyse-erreurs.md`, section 7].
3. **Combinaison modèle / règles** : évaluer la priorité aux règles hors domaine sur un **nouveau** jeu de requêtes
   réelles, étiquetées avant tout passage.
4. **M3** : entraîner aussi sur des plans aux réglages normaux du serveur et sur des requêtes de plus de 10 s.
5. **Infrastructure** : TPC-H en CI (ou un sous-ensemble versionné), exécution asynchrone de `/recommend`, plus de
   mémoire pour la VM Docker.

---

## Annexe A. Corrections à reporter sur les livrables figés

| Livrable | Passage | Correction |
|---|---|---|
| L3, 3.4 | « cause prédite "index manquant" (91 %) » | Mesuré : `jointure_inadaptee` (0,981) [PR #53] |
| L3, 3.4 | « M2 classe `lineitem (l_orderkey, l_quantity)` en premier » | Candidat hors du domaine de M2, vérifié d'office par HypoPG ; M2 le classerait 7e [`docs/t10-combinaison.md`] |
| L3, 3.4 | « Q18 en tête avec 38 % du temps total » | Valeur illustrative ; 20,4 % dans l'export de T3 (section 5.1) |
| L3, 3.1, étape 5 | Candidats des `WHERE`, `JOIN`, `ORDER BY` | Ajouter la famille « clé de `GROUP BY` + colonne agrégée » [PR #53] |
| L4, 4.1, T10 | Critère Q18 | Préciser que l'index vient de la famille hors domaine, pas d'un classement par M2 [PR #53] |
| L4, 4.1 et 4.2 | Calendrier sur 4 semaines | Semaines 2 à 4 réalisées du 2 au 4 décembre 2026 (section 5.4) |
| L4, 4.1, T11 | « Dépend de T7 » | Dépend aussi de T10 et T15 [PR #54] |

## Annexe B. Sources

| Fichier ou PR | Contenu |
|---|---|
| `results/metrics.json` | Indicateurs de L1 (T14, complété par T16) |
| `results/m1_metrics.json`, `m2_metrics.json`, `m3_metrics.json` | Métriques d'entraînement et des gabarits mis de côté (T7, T9, T15) |
| `results/m3_workload_check.json` | M3 sur les plans normaux (T15) |
| `results/d2_confirmation.json` | 50 confirmations réelles de D2 (T8) |
| `results/real_gains.json`, `real_gains.csv` | Gains réels des index proposés (T16) |
| `results/t10_q18.json`, `t14_cas.json` | Q18 par l'agent (T10) ; détail des 24 cas (T14) |
| `docs/t10-combinaison.md`, `docs/t16-analyse-erreurs.md`, `docs/t9-regle-reference.md` | Décisions de l'agent, analyse des erreurs, règle de référence de M2 |
| `docs/models/` | Fiches des modèles M1, M1-est, M2, M3 |
| PR #46 à #58 | T5, T8, T6, T7, T9, T15, T10, T11, T12, T13, T14, T16 |
