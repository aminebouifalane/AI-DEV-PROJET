# Outil dbgen de TPC-H (dépôt electrum/tpch-dbgen, version 2.13.0), compilé pour Linux.
# Sert à générer les données (T2) et les requêtes avec qgen (T3).
FROM debian:bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Commit figé pour la reproductibilité (dernier commit du dépôt, novembre 2011).
ARG DBGEN_COMMIT=32f1c1b92d1664dba542e927d23d86ffa57aa253

# Le makefile du dépôt est réglé pour MAC : on force LINUX.
# DATABASE ne change que la syntaxe des requêtes produites par qgen.
RUN git clone https://github.com/electrum/tpch-dbgen.git /opt/dbgen \
    && cd /opt/dbgen \
    && git checkout "$DBGEN_COMMIT" \
    && make MACHINE=LINUX DATABASE=ORACLE dbgen qgen

WORKDIR /opt/dbgen
ENV DSS_CONFIG=/opt/dbgen
