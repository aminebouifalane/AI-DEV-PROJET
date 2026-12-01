-- Charge complémentaire : commandes d'un client très actif de orders_skew (client 42).
-- Valeur fréquente absente des statistiques MCV : l'optimiseur sous-estime le nombre de lignes.
select
    o_orderpriority,
    count(*) as nb_commandes,
    sum(o_totalprice) as montant
from orders_skew
where o_custkey = 42
group by o_orderpriority
order by o_orderpriority;
