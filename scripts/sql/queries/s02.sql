-- Charge complémentaire : jointure clients / orders_skew sur les 100 premiers clients (très actifs).
select
    c_mktsegment,
    count(*) as nb_commandes,
    avg(o_totalprice) as panier_moyen
from customer
    join orders_skew on o_custkey = c_custkey
where c_custkey between 1 and 100
group by c_mktsegment
order by c_mktsegment;
