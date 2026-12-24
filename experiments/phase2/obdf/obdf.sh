#!/bin/bash
# OBDF side of phases 3-4: Dremio (DuckDB connector) over copies of the sites' DuckDB files, and Ontop on Dremio.
# Run on the server from experiments/phase2, after phase 2's endpoints are configured for the federation (./smoke.sh or
# phase34.sh configures them); the DuckDB files are copied from the endpoints, so the data is the same byte for byte.
#
#   ./obdf/obdf.sh build                   # once: builds the Dremio image (compiles the connector; needs internet)
#   ./obdf/obdf.sh probe base A B C        # spike: Dremio sees the three DuckDB files? prints the layout
#   ./obdf/obdf.sh up base A B C           # copies the files, creates the views, starts Ontop on Dremio, answers one query
set -euo pipefail
cd "$(dirname "$0")/.."
CMD=$1; shift
case "$CMD" in
  build)
    docker compose build dremio
    ;;
  probe|up)
    FED=$1; shift
    SITES=("$@")
    python3 obdf/obdf_files.py "$FED"
    docker compose up -d dremio ep-obdf
    docker compose exec -T -u root dremio mkdir -p /obdf-db
    for s in "${SITES[@]}"; do
      svc="ep-$(echo "$s" | tr 'A-Z' 'a-z')"
      docker compose cp "$svc:/app/myapp/obda/mydatabase.duckdb" "/tmp/site$s.duckdb"
      docker compose cp "/tmp/site$s.duckdb" "dremio:/obdf-db/site$s.duckdb"
      rm -f "/tmp/site$s.duckdb"
    done
    docker compose exec -T -u root dremio chmod -R a+rX /obdf-db
    docker compose exec -T -u root central rm -rf /tmp/p2
    docker compose cp "generated/$FED" "central:/tmp/p2"
    docker compose cp obdf/setup_dremio.py central:/tmp/p2/obdf/setup_dremio.py 2>/dev/null || {
      docker compose exec -T -u root central mkdir -p /tmp/p2/obdf; docker compose cp obdf/setup_dremio.py central:/tmp/p2/obdf/setup_dremio.py; }
    if [ "$CMD" = probe ]; then
      docker compose exec -T central python /tmp/p2/obdf/setup_dremio.py --dir /tmp/p2 --host dremio --probe
      exit 0
    fi
    docker compose exec -T central python /tmp/p2/obdf/setup_dremio.py --dir /tmp/p2 --host dremio
    # Ontop (the endpoint image: Java + Ontop) with the Dremio JDBC driver, same ontology as HDN, the OBDF mapping
    DRV=$(docker compose exec -T dremio sh -c 'ls /opt/dremio/jars/jdbc-driver/dremio-jdbc-driver-*.jar | head -1' | tr -d '\r')
    echo "dremio jdbc driver: $DRV"
    docker compose cp "dremio:$DRV" /tmp/dremio-jdbc.jar
    docker compose exec -T -u root ep-obdf mkdir -p /obdf
    docker compose cp /tmp/dremio-jdbc.jar ep-obdf:/app/myapp/obda/jdbc/dremio-jdbc.jar
    docker compose cp "generated/$FED/obdf/obdf.obda" ep-obdf:/obdf/obdf.obda
    docker compose cp "generated/$FED/ontology.ttl" ep-obdf:/obdf/ontology.ttl
    docker compose exec -T -u root ep-obdf sh -c 'chmod -R a+rX /obdf /app/myapp/obda/jdbc'
    docker compose exec -T ep-obdf sh -c 'cat > /tmp/obdf.properties <<EOP
jdbc.url = jdbc:dremio:direct=dremio:31010
jdbc.driver = com.dremio.jdbc.Driver
jdbc.user = hdnadmin
jdbc.password = $DREMIO_PASSWORD
EOP
pkill -f "ontop" || true
cd /app/myapp/obda && ONTOP_JAVA_ARGS="--add-opens=java.base/java.nio=ALL-UNNAMED --add-opens=java.base/jdk.internal.misc=ALL-UNNAMED --add-opens=java.base/sun.nio.ch=ALL-UNNAMED -Dio.netty.tryReflectionSetAccessible=true -Dcdjd.io.netty.tryReflectionSetAccessible=true -Xmx3g" setsid nohup ./ontop endpoint -m /obdf/obdf.obda -t /obdf/ontology.ttl -p /tmp/obdf.properties -x imports/catalog-v001.xml > /tmp/ontop-obdf.log 2>&1 &
for i in $(seq 1 90); do
  python -c "import urllib.request as u,urllib.parse as p;u.urlopen(u.Request(\"http://127.0.0.1:8080/sparql\", data=p.urlencode({\"query\":\"ASK {?s ?p ?o}\"}).encode(), headers={\"Accept\":\"application/sparql-results+json\"}), timeout=5)" 2>/dev/null && { echo "Ontop on Dremio: up"; exit 0; }
  sleep 2
done
tail -30 /tmp/ontop-obdf.log; exit 1'
    ;;
  *) echo "usage: obdf.sh build | probe FED SITES... | up FED SITES..."; exit 1 ;;
esac
