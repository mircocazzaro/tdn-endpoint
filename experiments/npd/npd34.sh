#!/bin/bash
# Phases 3-4 on the real NPD database: HDN (protocol v1, through Central) against OBDF (Ontop on Dremio), same data, same ontology.
# On the server, from experiments/npd, with the compose project of phase 2 configured (.env, images built, ./obdf/obdf.sh build done):
#
#   ./npd34.sh prep                      # once: the benchmark checkout, the real database in DuckDB (shared volume)
#   ./npd34.sh run 3  [--repeat 3 --warmup 1]      # total scale 3 = 1 copy of the database per site
#   ./npd34.sh run 30 [--only q01,q02]             # 10 copies per site
#   ./npd34.sh run 300 --query-timeout 120         # 100 copies per site
#
# Options of run: --only ID,ID  --skip ID,ID  --repeat N  --warmup N  --query-timeout SECONDS (a slower query is measured once)
set -euo pipefail
NPD="$(cd "$(dirname "$0")" && pwd)"
cd "$NPD/../phase2"
CMD=${1:?usage: npd34.sh prep | run SCALE [options]}; shift

case "$CMD" in
  prep)
    BENCH=${NPD_BENCH:-$HOME/hdn-exp/npd-benchmark}
    if [ ! -d "$BENCH/.git" ]; then
      git clone --depth 1 --filter=blob:none --sparse https://github.com/ontop/npd-benchmark "$BENCH"
    fi
    git -C "$BENCH" sparse-checkout set data/postgres
    docker compose up -d ep-a ep-b ep-c central
    docker compose exec -T -u root ep-a sh -c 'chown hdn /sitedb && chmod 777 /sitedb'
    docker compose exec -T -u root ep-a rm -rf /tmp/npd /tmp/npd-bench
    docker compose cp "$NPD" ep-a:/tmp/npd
    docker compose exec -T -u root ep-a mkdir -p /tmp/npd-bench
    docker compose cp "$BENCH/data" ep-a:/tmp/npd-bench/data
    docker compose exec -T ep-a python /tmp/npd/convert_npd.py /tmp/npd-bench /sitedb
    docker compose exec -T ep-a ls -l /sitedb
    ;;
  run)
    SCALE=${1:?scale}; shift
    EXTRA=()
    while [ $# -gt 0 ]; do
      case "$1" in
        --only|--skip|--repeat|--warmup|--query-timeout) EXTRA+=("$1" "$2"); shift 2 ;;
        *) echo "unknown argument $1"; exit 1 ;;
      esac
    done
    [ $((SCALE % 3)) -eq 0 ] || { echo "the scale is split over 3 sites: use 3, 30, 300"; exit 1; }
    M=$((SCALE / 3))
    mkdir -p results
    echo "== scale $SCALE: $M copies of the NPD database per site"
    # the DuckDB files are about to be rewritten: nothing else may hold them
    docker compose stop dremio ep-obdf
    PIDS=()
    i=0
    for pair in A=ep-a B=ep-b C=ep-c; do
      s="${pair%%=*}"; svc="${pair#*=}"
      (
        docker compose exec -T -u root "$svc" rm -rf /tmp/npd
        docker compose cp "$NPD" "$svc:/tmp/npd"
        docker compose exec -T "$svc" python /tmp/npd/setup_site_npd.py --dir /tmp/npd/generated --site "$s" --index "$i" --copies "$M"
      ) 2>&1 | sed "s/^/[$s] /" &
      PIDS+=($!)
      i=$((i + 1))
    done
    for p in "${PIDS[@]}"; do wait "$p"; done
    echo "== OBDF: Dremio and Ontop"
    ./obdf/obdf.sh up "$NPD/generated" A B C
    echo "== Central"
    docker compose exec -T -u root central rm -f "/tmp/obdf_npd_x$SCALE.json"
    docker compose cp run_obdf.py central:/tmp/p2/run_obdf.py
    docker compose cp setup_central.py central:/tmp/p2/setup_central.py
    docker compose exec -T central python /tmp/p2/setup_central.py --sites A=ep-a,B=ep-b,C=ep-c
    docker compose exec -T central python /tmp/p2/run_obdf.py --dir /tmp/p2 --out "/tmp/obdf_npd_x$SCALE.json" \
      --sites A,B,C --obdf http://ep-obdf:8080 ${EXTRA[@]+"${EXTRA[@]}"}
    docker compose cp "central:/tmp/obdf_npd_x$SCALE.json" "results/obdf_npd_x$SCALE.json"
    echo "saved results/obdf_npd_x$SCALE.json"
    ;;
  *) echo "usage: npd34.sh prep | run SCALE [options]"; exit 1 ;;
esac
