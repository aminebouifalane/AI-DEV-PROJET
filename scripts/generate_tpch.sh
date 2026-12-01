#!/usr/bin/env bash
# T2 : génère les fichiers TPC-H aux facteurs d'échelle 0,1 et 1 avec dbgen 2.14.0 (Docker).
#
# Sortie (non versionnée) : data/raw/sf01/*.tbl, data/raw/sf1/*.tbl, data/raw/SHA256SUMS
# Les lignes sont délimitées par « | », sans « | » final, prêtes pour COPY.
#
# Reproductibilité : dbgen est déterministe. La première exécution enregistre les empreintes
# SHA-256 dans scripts/tpch.sha256 (fichier à versionner) ; les suivantes les comparent et
# échouent au moindre écart.
#
# Usage : bash scripts/generate_tpch.sh
set -euo pipefail

# Git Bash / MSYS2 : ne pas convertir les chemins passés à docker.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

cd "$(dirname "$0")/.."

IMAGE=agentdb/tpch-dbgen:2.14.0
RAW=data/raw
REF=scripts/tpch.sha256

echo "== Construction de l'image $IMAGE"
docker build --quiet -t "$IMAGE" tools/dbgen

echo "== Génération SF 0,1 et SF 1 (environ 1,1 Go, 1 à 3 minutes)"
rm -rf "$RAW/sf01" "$RAW/sf1" "$RAW/SHA256SUMS"
mkdir -p "$RAW"
# Pas de -t : le terminal corromprait l'archive binaire transmise par le tube.
docker run --rm "$IMAGE" | tar -xf - -C "$RAW"

echo "== Vérification de l'intégrité des fichiers copiés"
(cd "$RAW" && sha256sum --check --quiet SHA256SUMS)

if [ -f "$REF" ]; then
    if diff <(tr -d '\r' < "$REF") "$RAW/SHA256SUMS"; then
        echo "OK : fichiers identiques à la référence $REF (génération reproductible)"
    else
        echo "ERREUR : les fichiers diffèrent de la référence $REF" >&2
        exit 1
    fi
else
    cp "$RAW/SHA256SUMS" "$REF"
    echo "Première génération : empreintes enregistrées dans $REF (à versionner)"
fi

wc -l "$RAW"/sf01/*.tbl "$RAW"/sf1/*.tbl
