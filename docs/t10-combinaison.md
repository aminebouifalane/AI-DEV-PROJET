# T10 : combinaison des modèles et des règles dans l'agent

Rédigé par Amine Bouifalane le 3 décembre 2026, **avant** la mesure de Q18 par l'agent. Ce
document fixe les décisions ; Q18 est ensuite mesuré une seule fois, sans réglage après, et le
résultat est rapporté tel quel (section 5).

## 1. Cause affichée

- Plan exécuté (exemplaire de `queries.jsonl`, `EXPLAIN (ANALYZE, BUFFERS)`) : cause de **M1**.
- Plan non exécuté (pas d'exemplaire, ou délai dépassé) : cause de **M1-est**, affichée comme
  « cause estimée sans exécution ». Le tableau des requêtes lentes (E1) utilise toujours M1-est
  sur `EXPLAIN` seul, pour ne pas exécuter 10 requêtes.
- Confiance : probabilité de la classe prédite (`predict_proba`).
- 3 caractéristiques décisives : `pred_contrib` de LightGBM **pour la classe prédite**, triées
  par contribution **positive** décroissante (seules les contributions > 0 sont retenues ; il
  peut y en avoir moins de 3).
- Les règles de T4 (`src/rules.py`) sont affichées comme **second avis**, avec leur
  justification chiffrée. Elles ne changent jamais la cause affichée.

## 2. Déclenchement de la recherche d'index

La recherche est lancée si **M1 (ou M1-est) prédit une cause qu'un index peut corriger**
(`index_manquant`, `tri_disque`, `jointure_inadaptee` : livrable 3, section 3.5) **ou si les
règles disent `index_manquant`**.

Justification par le coût, sans mesure en hors pli : un déclenchement inutile ne coûte que
quelques `EXPLAIN` avec HypoPG (quelques millisecondes chacun), et aucun index n'est proposé
sans gain vérifié > 20 %. Un déclenchement manqué, lui, fait perdre un index utile.

## 3. Candidats vérifiés par HypoPG

1. **Candidats du domaine de M2** (colonnes des `WHERE`, `JOIN`, `ORDER BY`, simples et
   composés de 2, `src/candidates.py`, comme D2) : M2 prédit le gain, les **3 premiers** sont
   vérifiés (livrable 1, 1.3 et 1.4). Aucune autre façon de choisir n'est comparée.
2. **Candidats hors du domaine de M2** : famille « clé de `GROUP BY` + colonne agrégée »
   (index couvrant composé de 2 colonnes d'une même table : une colonne du `GROUP BY` d'une
   portée de la requête, puis une colonne lue par un agrégat `sum`, `avg`, `min`, `max` ou
   `count` dans la même portée). D2 n'en contient aucun : M2 n'a aucune base pour les classer.
   **Ils sont donc toujours tous vérifiés par HypoPG, en plus des 3 premiers de M2.** Les
   mêmes exclusions qu'en D2 s'appliquent (préfixe de la clé primaire, tables `nation` et
   `region`).
3. Un index n'est proposé que si son **gain vérifié par HypoPG dépasse 20 %**.
   `hypopg_reset()` est appelé après chaque candidat, dans un `finally`.

**Origine de la règle 2 :** le besoin a été révélé par la mesure de Q18 lors de la préparation
de T10 (3 décembre 2026, SF 1). L'index cible `lineitem (l_orderkey, l_quantity)` n'est pas
produit par le générateur de D2, car `l_quantity` n'apparaît que dans `HAVING sum(l_quantity)`
d'une sous-requête groupée par `l_orderkey`. Mesures de cette préparation : gain HypoPG 43,9 % ;
M2 lui prédit 16,1 et le classerait 7e parmi 17 candidats. La règle est générale (elle
s'applique à toute requête), mais **elle a été conçue après avoir vu Q18** : Q18 ne peut donc
pas servir de preuve de sa valeur, ce que le rapport doit dire.

## 4. Hors du domaine appris

- `est_has_subplan` vaut 0 dans les 3 388 plans de D1 : si le plan contient un SubPlan, la
  réponse porte le signal « hors domaine appris » et précise que la confiance de M1 / M1-est
  n'est pas fiable. Le déclenchement reste celui de la section 2 (la clause « sous-requête
  corrélée » de `r_index_manquant`, écrite en T4 avant D1, y contribue).
- Aucun seuil, aucune règle de ce document n'a été choisi en regardant les 6 gabarits mis de
  côté (t05, t11, t14, t19, t21, t23). t23, où les règles battent M1, est seulement cité comme
  motif du « second avis ».

## 5. Résultat de Q18 (mesuré une fois après rédaction des sections 1 à 4)

Les sections 1 à 4 ont été écrites avant la mesure ; leur empreinte sha256 à ce moment-là
(fichier entier, section 5 alors vide) était
`35e630b481f261e2153855f1bd1ef6cc60c71ebac5c9d4f7e5b19fb62f329c93`.

Mesure unique : 3 décembre 2026, 17 h 20 (UTC), base `tpch` (SF 1), rôle `readonly_user`,
`scripts/run_agent.py q18 --db tpch --out results/t10_q18.json`. Rien n'a été réglé après.

| Élément | Résultat |
|---|---|
| Plan | `EXPLAIN ANALYZE` exécuté, agent complet en 36,7 s |
| Cause (M1) | `jointure_inadaptee`, confiance 0,981 |
| 3 caractéristiques décisives | `est_n_seq_scan` = 2 (+12,59) ; `est_plan_rows` = 100 (+1,33) ; `est_max_nl_outer_rows` = 54 986 (+0,11) |
| Second avis (règles) | `saine` |
| Recherche d'index | déclenchée par M1 (cause corrigible par un index) |
| 3 premiers de M2 | `orders (o_orderkey, o_totalprice)` 34,8 ; `orders (o_orderkey, o_orderdate)` 30,0 ; `orders (o_totalprice, o_orderdate)` 29,8 : **gain HypoPG de 0 % pour les trois** |
| Hors domaine de M2 | `lineitem (l_orderkey, l_quantity)` : **gain HypoPG 43,9 %** (coût 672 597 → 377 554) |
| Proposition | `CREATE INDEX ON lineitem (l_orderkey, l_quantity);` |
| Contrôles | index réels, `reltuples` / `relpages` et `pg_stat_statements` identiques avant et après ; aucun index hypothétique restant |

**Lecture honnête du résultat.**

- Le critère de L4 est atteint, **uniquement grâce à la règle 2 de la section 3**, conçue après
  avoir vu Q18. Les 3 candidats choisis par M2 n'apportent rien (0 %). Q18 ne prouve donc pas la
  valeur de la règle 2 ni celle de M2 ; il montre seulement que la chaîne fonctionne de bout en
  bout et que la vérification HypoPG empêche de proposer les 3 index inutiles de M2.
- La cause « jointure inadaptée » est discutable : le côté interne de la boucle imbriquée n'est
  exécuté que 57 fois. La contribution dominante vient de `est_n_seq_scan` (+12,59), la même
  valeur que pour Q03 à SF 0,1 : c'est un exemple de plus de la surprédiction de
  `jointure_inadaptee` notée en T7, à analyser en T16.
- Coût après : 377 554, contre 377 519 dans L3 (1er décembre). Écart de 0,01 %, cohérent avec
  la modification de `reltuples` par les créations réelles d'index de T8.
