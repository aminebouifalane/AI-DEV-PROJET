#!/bin/sh
# Exécuté dans le conteneur : génère SF 0,1 et SF 1, retire le « | » final de chaque ligne,
# calcule les empreintes SHA-256, puis écrit une archive tar sur la sortie standard.
# Tout message va sur stderr : stdout ne doit contenir que l'archive.
set -eu

for spec in "sf01 0.1" "sf1 1"; do
    set -- $spec
    mkdir -p "/out/$1"
    cd "/out/$1"
    echo "dbgen : facteur d'échelle $2 -> $1/" >&2
    /opt/dbgen/dbgen -q -f -s "$2" -b /opt/dbgen/dists.dss >&2
    for f in *.tbl; do
        sed -i 's/|$//' "$f"
    done
done

cd /out
sha256sum sf01/*.tbl sf1/*.tbl > SHA256SUMS
tar -cf - sf01 sf1 SHA256SUMS
