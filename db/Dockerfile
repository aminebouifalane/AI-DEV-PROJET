# Image PostgreSQL 16 + HypoPG pour l'agent de gestion de base de données (tâche T1).
# pg_stat_statements est déjà fourni par l'image officielle (contrib) ; HypoPG vient
# du dépôt apt.postgresql.org, déjà configuré dans l'image officielle.
FROM postgres:16-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends "postgresql-${PG_MAJOR}-hypopg" \
    && rm -rf /var/lib/apt/lists/*

# Script SQL d'initialisation (exécuté par initdb/00-init.sh au premier démarrage).
COPY init.sql /opt/agentdb/init.sql
COPY initdb/ /docker-entrypoint-initdb.d/

# Protection contre les fins de ligne Windows (CRLF), qui cassent les scripts shell.
RUN sed -i 's/\r$//' /opt/agentdb/init.sql /docker-entrypoint-initdb.d/*.sh \
    && chmod 0755 /docker-entrypoint-initdb.d/*.sh
