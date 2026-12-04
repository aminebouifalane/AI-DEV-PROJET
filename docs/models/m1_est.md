# Fiche du modèle M1-est : cause de lenteur sans exécution

Tâche T7 (Amine Bouifalane), PR #49. Source : `results/m1_metrics.json`.

| Élément | Valeur |
|---|---|
| Fichier | `models/m1_est.joblib` = `{"model", "features", "classes"}` (1,9 Mo) |
| Rôle | Même classification que M1 quand la requête n'est pas exécutée : tableau E1, `/estimate` (F3), repli quand `EXPLAIN ANALYZE` dépasse le délai |
| Algorithme | LightGBM, 200 arbres, `learning_rate` 0,1, 15 feuilles |
| Variables | 15 `est_*` seulement (aucune valeur mesurée ; vérifié par les tests anti-fuite de T6 et de la CI) |
| Données et validation | Identiques à M1 (D1, `GroupKFold` par gabarit, 6 gabarits mis de côté) |

## Métriques (6 gabarits mis de côté)

| Indicateur | M1-est | Objectif L1 |
|---|---|---|
| F1 macro | **0,775** (SF 0,1 : 0,798 ; SF 1 : 0,752) | aucun seuil fixé : valeur rapportée |
| F1 macro en validation croisée | 0,8126 | – |

F1 par classe : `index_manquant` 0,605 ; `tri_disque` 0,686 ; `jointure_inadaptee` 0,912 ; `mauvaise_estimation` 0,747 ;
`fonction_colonne` 1,000 ; `saine` 0,700.

## Limites

- Nettement moins fiable que M1 (0,775 contre 0,933) : le tri sur disque et l'erreur d'estimation ne se voient
  vraiment qu'à l'exécution. L'interface affiche « cause estimée sans exécution ».
- Mêmes limites de domaine que M1 (aucun SubPlan dans D1, défauts synthétiques).
