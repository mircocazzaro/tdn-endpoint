#!/bin/bash
# Phases 3-4: HDN (v1, through Central) against OBDF (Ontop on Dremio over copies of the same DuckDB files, same ontology).
# On the server, with the containers up (docker compose up -d) and the Dremio image built (./obdf/obdf.sh build):
#
#   ./phase34.sh base --repeat 10
#   ./phase34.sh base_x100 --repeat 10
#   ./phase34.sh base_x100 --only J02_both_kinds_three_sites --repeat 3
set -euo pipefail
cd "$(dirname "$0")"
FED=$1; shift
EXTRA=()
while [ $# -gt 0 ]; do
  case "$1" in
    --only|--skip|--repeat|--warmup) EXTRA+=("$1" "$2"); shift 2 ;;
    *) echo "unknown argument $1"; exit 1 ;;
  esac
done
mkdir -p results
for pair in A=ep-a B=ep-b C=ep-c; do
  s="${pair%%=*}"; svc="${pair#*=}"
  echo "== configuring $s on $svc"
  docker compose exec -T -u root "$svc" rm -rf /tmp/p2
  docker compose cp "generated/$FED" "$svc:/tmp/p2"
  docker compose cp setup_site.py "$svc:/tmp/p2/setup_site.py"
  docker compose exec -T "$svc" python /tmp/p2/setup_site.py --dir /tmp/p2 --site "$s"
done
echo "== OBDF: Dremio and Ontop"
./obdf/obdf.sh up "$FED" A B C
echo "== Central"
docker compose exec -T -u root central rm -f "/tmp/obdf_$FED.json"
docker compose cp run_obdf.py central:/tmp/p2/run_obdf.py
docker compose cp setup_central.py central:/tmp/p2/setup_central.py
docker compose exec -T central python /tmp/p2/setup_central.py --sites A=ep-a,B=ep-b,C=ep-c
docker compose exec -T central python /tmp/p2/run_obdf.py --dir /tmp/p2 --out "/tmp/obdf_$FED.json" \
  --sites A,B,C --obdf http://ep-obdf:8080 ${EXTRA[@]+"${EXTRA[@]}"}
docker compose cp "central:/tmp/obdf_$FED.json" "results/obdf_$FED.json"
echo "saved results/obdf_$FED.json"
