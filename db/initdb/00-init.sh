#!/usr/bin/env bash
# Exécuté une seule fois par l'image officielle, au premier démarrage sur un volume vide.
# Passe les variables d'environnement à init.sql (le mot de passe ne figure dans aucun fichier).
set -euo pipefail

: "${READONLY_PASSWORD:?READONLY_PASSWORD doit être défini dans .env}"

psql -v ON_ERROR_STOP=1 \
    --username "$POSTGRES_USER" \
    --dbname postgres \
    -v main_db="$POSTGRES_DB" \
    -v sf01_db="${TPCH_SF01_DB:-tpch_sf01}" \
    -v ro_password="$READONLY_PASSWORD" \
    -f /opt/agentdb/init.sql
