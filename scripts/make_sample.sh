#!/usr/bin/env bash
# T2 : produit le vrai data/sample/ à partir de la base tpch (SF 1) chargée par load_tpch.py.
#
#   data/sample/schema.sql            schéma des 8 tables (pg_dump), clés primaires, aucun index
#   data/sample/tables/<table>_100.csv 100 premières lignes de chaque table, triées par clé
#
# Les fichiers ajoutés plus tard (requêtes, plans, export pg_stat_statements : T3 ; extraits
# de D1 et D2 : T5, T8) ne sont pas touchés par ce script.
# Passe par « docker exec » : aucun client psql n'est nécessaire sur le poste.
#
# Usage : bash scripts/make_sample.sh
set -euo pipefail

export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

cd "$(dirname "$0")/.."

CONTAINER="${PG_CONTAINER:-agent_db_postgres}"
DB="${SAMPLE_DB:-tpch}"
OUT=data/sample
PGUSER_IN="$(docker exec "$CONTAINER" printenv POSTGRES_USER)"

# Clé de tri de chaque table (sa clé primaire).
declare -A ORDER_BY=(
    [region]="r_regionkey"
    [nation]="n_nationkey"
    [part]="p_partkey"
    [supplier]="s_suppkey"
    [partsupp]="ps_partkey, ps_suppkey"
    [customer]="c_custkey"
    [orders]="o_orderkey"
    [lineitem]="l_orderkey, l_linenumber"
)
TABLES=(region nation part supplier partsupp customer orders lineitem)

mkdir -p "$OUT/tables"

echo "== $OUT/schema.sql"
dump_args=()
for t in "${TABLES[@]}"; do
    dump_args+=(--table "public.$t")
done
# Les lignes \restrict / \unrestrict (clé aléatoire, PostgreSQL >= 16.10) sont retirées
# pour que le fichier soit identique d'une exécution à l'autre.
docker exec "$CONTAINER" pg_dump -U "$PGUSER_IN" -d "$DB" --schema-only --no-owner \
    --no-privileges "${dump_args[@]}" \
    | sed -E '/^\\(un)?restrict /d' > "$OUT/schema.sql"

for t in "${TABLES[@]}"; do
    echo "== $OUT/tables/${t}_100.csv"
    docker exec "$CONTAINER" psql -X -q -v ON_ERROR_STOP=1 -U "$PGUSER_IN" -d "$DB" -c \
        "COPY (SELECT * FROM $t ORDER BY ${ORDER_BY[$t]} LIMIT 100) TO STDOUT WITH (FORMAT csv, HEADER)" \
        > "$OUT/tables/${t}_100.csv"
done

du -sh "$OUT"
