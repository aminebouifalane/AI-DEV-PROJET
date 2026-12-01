-- T3 : table orders_skew, copie de orders avec une distribution déséquilibrée des clients.
-- 30 % des commandes sont réattribuées au 1 % de clients le plus actif (c_custkey 1 à n/100).
-- TPC-H est uniforme ; ce déséquilibre reproduit les valeurs très fréquentes du monde réel,
-- qui trompent les estimations de l'optimiseur (classe « mauvaise_estimation »).
-- Déterministe : le tirage repose sur hashint4(o_orderkey), sans random().

DROP TABLE IF EXISTS orders_skew;

CREATE TABLE orders_skew AS
WITH p AS (
    SELECT greatest(count(*) / 100, 1) AS n_hot FROM customer
)
SELECT
    o.o_orderkey,
    CASE
        WHEN (hashint4(o.o_orderkey)::bigint + 2147483648) % 100 < 30
            THEN 1 + ((hashint4(o.o_orderkey + 1)::bigint + 2147483648) % p.n_hot)::integer
        ELSE o.o_custkey
    END AS o_custkey,
    o.o_orderstatus,
    o.o_totalprice,
    o.o_orderdate,
    o.o_orderpriority,
    o.o_clerk,
    o.o_shippriority,
    o.o_comment
FROM orders o
CROSS JOIN p;

ALTER TABLE orders_skew ALTER COLUMN o_custkey SET NOT NULL;
ALTER TABLE orders_skew ADD CONSTRAINT orders_skew_pkey PRIMARY KEY (o_orderkey);
