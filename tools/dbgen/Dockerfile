# T2 : image qui compile dbgen (TPC-H 2.14.0, dépôt electrum/tpch-dbgen) et génère les données.
# Le commit est figé : les mêmes paramètres produisent toujours exactement les mêmes fichiers.
FROM debian:bookworm-slim AS build

ARG DBGEN_REPO=https://github.com/electrum/tpch-dbgen.git
ARG DBGEN_COMMIT=32f1c1b92d1664dba542e927d23d86ffa57aa253

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git gcc libc6-dev make \
    && rm -rf /var/lib/apt/lists/*

RUN git clone --quiet "$DBGEN_REPO" /src \
    && git -C /src checkout --quiet "$DBGEN_COMMIT"

WORKDIR /src
# MACHINE=LINUX : entiers 64 bits ; -fcommon : nécessaire avec gcc >= 10 pour ce vieux code C.
RUN make CC="gcc -fcommon" MACHINE=LINUX DATABASE=ORACLE WORKLOAD=TPCH dbgen

FROM debian:bookworm-slim
COPY --from=build /src/dbgen /src/dists.dss /opt/dbgen/
COPY generate.sh /opt/dbgen/generate.sh
ENTRYPOINT ["/bin/sh", "/opt/dbgen/generate.sh"]
