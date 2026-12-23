#!/bin/bash
# Phases 3-4: configure the three site endpoints and the centralised one, register them in Central, and measure latency and
# data volume of v1, legacy (HDN as it is) and centralised on the queries of a federation. On the server, containers up:
#
#   docker compose up -d                       # once: adds ep-all if the project was started before
#   ./phase34.sh base --repeat 10              # the tiny base federation, 34 queries
#   ./phase34.sh base_x100 --repeat 10         # the same federation with 100x the wellbores
#   ./phase34.sh base_x100 --only J02_both_kinds_three_sites --repeat 3
set -euo pipefail
cd "$(dirname "$0")"
FED=$1; shift
EXTRA=()
while [ $# -gt 0 ]; do
  case "$1" in
    --only|--repeat|--warmup) EXTRA+=("$1" "$2"); shift 2 ;;
    *) echo "unknown argument $1"; exit 1 ;;
  esac
done
[ -f "generated/$FED/site_ALL.sql" ] || { echo "generated/$FED has no centralised data: run site_files.py"; exit 1; }
mkdir -p results
for pair in A=ep-a B=ep-b C=ep-c ALL=ep-all; do
  s="${pair%%=*}"; svc="${pair#*=}"
  echo "== configuring $s on $svc"
  docker compose exec -T -u root "$svc" rm -rf /tmp/p2
  docker compose cp "generated/$FED" "$svc:/tmp/p2"
  docker compose cp setup_site.py "$svc:/tmp/p2/setup_site.py"
  docker compose exec -T "$svc" python /tmp/p2/setup_site.py --dir /tmp/p2 --site "$s"
done
echo "== Central"
docker compose exec -T -u root central rm -rf /tmp/p2 "/tmp/modes_$FED.json"
docker compose cp "generated/$FED" "central:/tmp/p2"
for f in setup_central.py run_modes.py; do docker compose cp "$f" "central:/tmp/p2/$f"; done
docker compose exec -T central python /tmp/p2/setup_central.py --sites A=ep-a,B=ep-b,C=ep-c,ALL=ep-all
docker compose exec -T central python /tmp/p2/run_modes.py --dir /tmp/p2 --out "/tmp/modes_$FED.json" \
  --sites A,B,C --central ALL ${EXTRA[@]+"${EXTRA[@]}"}
docker compose cp "central:/tmp/modes_$FED.json" "results/modes_$FED.json"
echo "saved results/modes_$FED.json"
