#!/usr/bin/env bash
# T2 : génère les fichiers TPC-H (.tbl) aux facteurs 0,1 et 1 avec dbgen, dans Docker.
# Sortie : data/raw/sf01/*.tbl et data/raw/sf1/*.tbl (non versionnés).
# dbgen est déterministe : relancer ce script redonne exactement les mêmes fichiers.
# Usage : bash scripts/generate_tpch.sh        (les deux facteurs)
#         bash scripts/generate_tpch.sh 0.1    (un seul facteur)
set -euo pipefail

cd "$(dirname "$0")/.."

IMAGE="agentdb/tpch-dbgen:2.13.0"

# Sous MSYS2 / Git Bash : empêche la conversion automatique des chemins (/out...).
export MSYS_NO_PATHCONV=1
if command -v cygpath >/dev/null 2>&1; then
    RAW_DIR="$(cygpath -m "$PWD/data/raw")"
else
    RAW_DIR="$PWD/data/raw"
fi

docker build -t "$IMAGE" tools/dbgen

if [ "$#" -gt 0 ]; then
    FACTEURS=("$@")
else
    FACTEURS=(0.1 1)
fi

for sf in "${FACTEURS[@]}"; do
    case "$sf" in
        0.1) dir=sf01 ;;
        1) dir=sf1 ;;
        *) echo "Facteur non prévu : $sf (choisir 0.1 ou 1)" >&2; exit 1 ;;
    esac
    mkdir -p "data/raw/$dir"
    echo "== Génération du facteur $sf dans data/raw/$dir"
    # dbgen termine chaque ligne par « | » : on le retire pour que COPY l'accepte.
    docker run --rm -v "$RAW_DIR/$dir:/out" -e DSS_PATH=/out "$IMAGE" \
        sh -c "./dbgen -s $sf -f -q && sed -i 's/|\$//' /out/*.tbl"
    wc -l "data/raw/$dir"/*.tbl
done
