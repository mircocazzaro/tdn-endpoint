#!/bin/bash
# Configure the endpoints of a federation, register them in Central, run its queries. Run on the server:
#
#   ./smoke.sh decisive A B                 # the decisive example, sites A and B (ep-a, ep-b)
#   ./smoke.sh base A B C --repeat 3        # the base federation, all queries, 3 repetitions
#   ./smoke.sh decisive A B --only J01_decisive
set -euo pipefail
cd "$(dirname "$0")"
FED=$1; shift
SITES=(); EXTRA=()
while [ $# -gt 0 ]; do
  case "$1" in
    --only|--repeat) EXTRA+=("$1" "$2"); shift 2 ;;
    *) SITES+=("$1"); shift ;;
  esac
done
[ -d "generated/$FED" ] || { echo "no generated/$FED: run site_files.py and commit its output"; exit 1; }
mkdir -p results
MAP=""
for s in "${SITES[@]}"; do
  svc="ep-$(echo "$s" | tr 'A-Z' 'a-z')"
  case "$s" in *=*) svc="${s#*=}"; s="${s%%=*}" ;; esac      # SITE=service, e.g. O=ep-a
  echo "== configuring site $s on $svc"
  docker compose exec -T -u root "$svc" rm -rf /tmp/p2     # docker cp creates it as root
  docker compose cp "generated/$FED" "$svc:/tmp/p2"
  docker compose cp setup_site.py "$svc:/tmp/p2/setup_site.py"
  docker compose exec -T "$svc" python /tmp/p2/setup_site.py --dir /tmp/p2 --site "$s"
  MAP="$MAP,$s=$svc"
done
MAP=${MAP#,}
echo "== Central"
docker compose exec -T -u root central rm -rf /tmp/p2 "/tmp/results_$FED.json"
docker compose cp "generated/$FED" "central:/tmp/p2"
docker compose cp setup_central.py central:/tmp/p2/setup_central.py
docker compose cp run_queries.py central:/tmp/p2/run_queries.py
docker compose exec -T central python /tmp/p2/setup_central.py --sites "$MAP"
docker compose exec -T central python /tmp/p2/run_queries.py --dir /tmp/p2 --out "/tmp/results_$FED.json" ${EXTRA[@]+"${EXTRA[@]}"}
docker compose cp "central:/tmp/results_$FED.json" "results/results_$FED.json"
echo "saved results/results_$FED.json"
