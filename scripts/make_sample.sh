#!/usr/bin/env bash
# T2 : produit data/sample/ à partir de la base tpch_sf01 chargée :
#   schema.sql (pg_dump du schéma) et tables/<table>_100.csv (100 premières lignes).
# T3 ajoutera les requêtes, l'export pg_stat_statements et les plans ; T5 et T8, D1 et D2.
# Usage : bash scripts/make_sample.sh   (la base doit tourner : docker compose up -d db)
set -euo pipefail

cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1

CONTENEUR="agent_db_postgres"
BASE="${TPCH_SF01_DB:-tpch_sf01}"
SORTIE="data/sample"
TABLES="region nation part supplier partsupp customer orders lineitem"

# Clé primaire de chaque table : tri stable, donc même échantillon à chaque exécution.
declare -A CLE=(
    [region]="r_regionkey"
    [nation]="n_nationkey"
    [part]="p_partkey"
    [supplier]="s_suppkey"
    [partsupp]="ps_partkey, ps_suppkey"
    [customer]="c_custkey"
    [orders]="o_orderkey"
    [lineitem]="l_orderkey, l_linenumber"
)

mkdir -p "$SORTIE/tables"

echo "== Schéma -> $SORTIE/schema.sql"
docker exec "$CONTENEUR" pg_dump -U postgres -d "$BASE" \
    --schema-only --no-owner --no-privileges -n public > "$SORTIE/schema.sql"

echo "== 100 lignes par table -> $SORTIE/tables/"
for t in $TABLES; do
    docker exec "$CONTENEUR" psql -X -q -v ON_ERROR_STOP=1 -U postgres -d "$BASE" \
        -c "COPY (SELECT * FROM $t ORDER BY ${CLE[$t]} LIMIT 100) TO STDOUT WITH (FORMAT csv, HEADER)" \
        > "$SORTIE/tables/${t}_100.csv"
done

wc -l "$SORTIE"/tables/*.csv
du -sh "$SORTIE"
