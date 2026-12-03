# T9 : règle de référence de M2 (fixée avant tout calcul)

Cette règle sert de référence honnête pour M2 (régression du gain d'un index candidat). Elle est
écrite et commitée **avant** tout code de T9 et avant tout calcul sur les gabarits mis de côté
(t05, t11, t14, t19, t21, t23). Elle ne sera plus modifiée après avoir vu les résultats.

Seule information déjà vue sur D2 au moment de l'écrire : le gain maximal et le label de chaque
gabarit (y compris ceux mis de côté) ; la règle n'a été évaluée sur aucune donnée.

## Règle « DBA », sans apprentissage

Pour chaque requête, les index candidats sont classés par ordre lexicographique décroissant sur :

1. `node_cost_share` : part du coût du plan sans index portée par la table du candidat ;
2. la clause de la 1re colonne (`column_position`) : filtre `where` = 3, jointure `join` = 2,
   tri `order_by` = 1 ;
3. `n_distinct` de la 1re colonne ;
4. le nombre de colonnes (2 avant 1).

En cas d'égalité complète : ordre alphabétique de `pair_id` (résultat déterministe).

Le candidat classé premier est le « meilleur index prédit » de la règle. Pour la corrélation de
Spearman, le score de la règle est le rang obtenu dans la requête (1 = premier ; le score utilisé
est l'opposé du rang).

Toutes ces variables sont connues avant HypoPG (plan sans index et `pg_stats`).
