# T16 : analyse des erreurs de M1

Analyse faite **uniquement à partir des résultats versionnés**, sans réentraînement ni nouveau calcul :
`results/m1_metrics.json` (T7, sha256 `422581fa…`), `results/t14_cas.json` (T14), `results/t10_q18.json` (T10),
`scripts/d1_templates.py`. Les tableaux extraits sont `results/m1_confusion.csv` et `results/m1_importances.csv`
(`scripts/m1_error_tables.py`, simple recopie).

## 1. Matrice de confusion de M1 sur les 6 gabarits mis de côté (815 plans)

Lignes : classe vraie ; colonnes : classe prédite.

| vraie \ prédite | index_manquant | tri_disque | jointure_inadaptee | mauvaise_estimation | fonction_colonne | saine |
|---|---|---|---|---|---|---|
| index_manquant | **96** | 0 | 24 | 0 | 0 | 0 |
| tri_disque | 0 | **136** | 0 | 0 | 0 | 0 |
| jointure_inadaptee | 0 | 0 | **124** | 0 | 0 | 0 |
| mauvaise_estimation | 0 | 0 | 0 | **145** | 0 | 0 |
| fonction_colonne | 0 | 0 | 8 | 0 | **162** | 0 |
| saine | 0 | 0 | 10 | 10 | 0 | **100** |

52 erreurs, dont **42 vers `jointure_inadaptee`**. La classe `jointure_inadaptee` n'est jamais manquée (rappel 1,00) :
M1 la prédit trop, pas trop peu.

## 2. Surprédiction de `jointure_inadaptee` : elle vient presque entièrement de t23

- Erreurs par gabarit (déduites de l'exactitude par gabarit) : **t23 : 42 erreurs sur 78** (exactitude 0,46), t21 : 10 sur 122,
  les 4 autres gabarits : 0.
- Les 24 erreurs `index_manquant → jointure_inadaptee` et les 8 `fonction_colonne → jointure_inadaptee` viennent
  forcément de t23 (seul gabarit imparfait contenant ces classes) : **au moins 32 des 42** erreurs vers `jointure_inadaptee`
  sont dans t23. La répartition des 20 erreurs `saine` entre t21 et t23 n'est pas lisible dans les fichiers versionnés
  (il faudrait la confusion par gabarit) ; nous ne l'affirmons pas.
- **Lecture** : t23 est une jointure `lineitem ⋈ part` (proche de TPC-H Q14) dont le défaut porte sur le filtre de
  `lineitem`, pas sur la jointure. Les 4 gabarits d'entraînement qui portent la classe `jointure_inadaptee`
  (t18, t20, t26, t27) sont tous des jointures à deux tables avec filtre. Pour M1, « une jointure de deux tables avec
  des balayages séquentiels » ressemble donc à `jointure_inadaptee`, quel que soit le défaut réel.
- **Importances** : `est_n_seq_scan` est la 3ᵉ variable (gain 0,153 ; baisse du F1 par permutation 0,181).
  C'est un compteur de structure, pas un signal de défaut : il sépare bien les gabarits d'entraînement mais se
  transpose mal à une jointure nouvelle.
- Les règles de T4 classent t23 parfaitement (F1 1,00) : elles ne disent `jointure_inadaptee` que si une boucle
  imbriquée exécute son côté interne un grand nombre de fois (`act_max_inner_loops`, mesuré), et `index_manquant`
  sur le nombre de lignes lues par le balayage séquentiel et la part rejetée par le filtre (`src/rules.py`).
  Elles décrivent le mécanisme du défaut, pas la forme du plan.

## 3. Q17, Q20 et Q18 : les trois requêtes TPC-H réelles sont prédites `jointure_inadaptee`

| Cas | Attendue | M1 (confiance) | Règles T4 | Hors domaine |
|---|---|---|---|---|
| Q17 (SF 0,1) | index_manquant | jointure_inadaptee (0,973) | **index_manquant** | oui (SubPlan) |
| Q20 (SF 0,1) | index_manquant | jointure_inadaptee (1,000) | **index_manquant** | oui (SubPlan) |
| Q18 (SF 1) | index_manquant | jointure_inadaptee (0,981) | saine | non |

- **Q17 et Q20** contiennent un SubPlan. `est_has_subplan` a une importance **nulle** (gain 0, permutation 0) : la
  variable est constante dans D1, M1 n'a donc **jamais appris** ce que signifie un SubPlan. Ce sont des plans hors
  domaine, et la confiance affichée (0,97 et 1,00) n'a aucune valeur. L'agent le signale déjà (T10).
  Les règles, elles, ont une branche écrite à la main pour ce cas (« sous-requête corrélée exécutée N fois sans
  index ») : c'est pourquoi elles réussissent là où M1 échoue.
- **Q18** n'a pas de SubPlan (`IN` réécrit en semi-jointure) mais a la même signature que t23 : `est_n_seq_scan` = 2
  (contribution +12,59, T10), 3 jointures. Le défaut (agrégation complète de `lineitem` faute d'index
  `(l_orderkey, l_quantity)`) ne ressemble à aucun défaut synthétique de D1. Ce cas est de plus contaminé
  (règle de candidats conçue après l'avoir vu, T10).
- **La confiance de M1 ne sert pas d'alarme** : les 5 erreurs de T14 ont une confiance de 0,91 à 1,00.

## 4. h06 et h07 (`mauvaise_estimation` prédite `index_manquant`)

Prédicats corrélés écrits à la main. M1 et les règles se trompent **tous deux** (`index_manquant`). Sur les gabarits
mis de côté, M1 reconnaît bien `mauvaise_estimation` (145 sur 145), parce que D1 la produit en faussant les
statistiques de colonnes précises (`me_columns`). Une erreur d'estimation due à une **corrélation** entre
colonnes, avec un balayage séquentiel filtré, n'existe pas dans D1 : c'est une autre forme du même défaut.

## 5. Requêtes écrites contre requêtes réelles

| | Cause correcte (M1) |
|---|---|
| Requêtes écrites par nous (h01 à h09) | 7 sur 9 |
| Requêtes TPC-H réelles (Q17, Q18, Q20) | 0 sur 3 |

Cela confirme la limite 4 de L1 (1.8, défauts synthétiques) : le F1 macro de 0,933 mesure la généralisation
**à d'autres gabarits du même générateur**, pas à des requêtes réelles. Nos requêtes écrites à la main ont été
contrôlées par la définition des étiquettes de D1, et elles en restent proches. Trois requêtes réelles sont trop peu
pour chiffrer l'écart, mais aucune n'est bien classée.

## 6. Piste non appliquée : règles prioritaires hors domaine

- Sur T14, une règle « si le plan est hors domaine (SubPlan), afficher la cause des règles » corrigerait Q17 et Q20,
  soit **9 sur 12** au lieu de 7, au niveau de l'objectif de L1.
- **Elle n'est pas appliquée** : elle a été trouvée en lisant le jeu de test. L'appliquer et annoncer 9 sur 12 serait
  un réglage sur le jeu de test.
- **Elle ne peut pas être validée sur D1** : aucun plan de D1 ne contient de SubPlan (importance nulle de
  `est_has_subplan`). Il faudrait un nouveau jeu de requêtes réelles avec SubPlan (par exemple les autres requêtes
  TPC-H à sous-requête corrélée), étiquetées avant tout passage.
- Elle ne corrigerait pas Q18 (règles : `saine`) ni h06 / h07 (règles : `index_manquant`).

## 7. Pistes pour une version suivante (non faites)

1. Ajouter à D1 des gabarits de jointure dont le défaut n'est **pas** la jointure (comme t23), pour casser l'association
   « deux balayages séquentiels = `jointure_inadaptee` ».
2. Remplacer les compteurs bruts (`est_n_seq_scan`) par des parts de coût, comme le font les règles.
3. Ajouter des plans avec SubPlan et des erreurs d'estimation par corrélation.
4. Toute modification doit être évaluée sur un jeu de test nouveau : celui de T14 est désormais connu.
