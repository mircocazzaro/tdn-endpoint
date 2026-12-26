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
    if [ -d "generated/$FED" ]; then
      GEN="generated/$FED"
      python3 obdf/obdf_files.py "$FED"
    else
      GEN="$FED"                                  # a directory (the real NPD federation, made by experiments/npd/make_federation.py)
    fi
    DBDIR=$(python3 -c "import json,sys; print(json.load(open('$GEN/obdf/views.json')).get('db_dir',''))")
    SUFFIX=$(python3 -c "import json,sys; print(json.load(open('$GEN/obdf/views.json')).get('jdbc_url_suffix',''))")
    docker compose up -d dremio ep-obdf
    docker compose exec -T -u root dremio mkdir -p /obdf-db
    if [ -z "$DBDIR" ]; then
      for s in "${SITES[@]}"; do
        svc="ep-$(echo "$s" | tr 'A-Z' 'a-z')"
        docker compose cp "$svc:/app/myapp/obda/mydatabase.duckdb" "/tmp/site$s.duckdb"
        docker compose cp "/tmp/site$s.duckdb" "dremio:/obdf-db/site$s.duckdb"
        rm -f "/tmp/site$s.duckdb"
      done
      docker compose exec -T -u root dremio chmod -R a+rX /obdf-db
    fi
    # Dremio keeps connections open to the DuckDB files it saw first: after replacing them (another federation) it must restart
    # to read the new ones. Users, sources and views live in its volume and survive; setup_dremio.py waits for the server.
    docker compose restart dremio
    docker compose exec -T -u root central rm -rf /tmp/p2
    docker compose cp "$GEN" "central:/tmp/p2"
    docker compose cp obdf/setup_dremio.py central:/tmp/p2/obdf/setup_dremio.py 2>/dev/null || {
      docker compose exec -T -u root central mkdir -p /tmp/p2/obdf; docker compose cp obdf/setup_dremio.py central:/tmp/p2/obdf/setup_dremio.py; }
    if [ "$CMD" = probe ]; then
      docker compose exec -T central python /tmp/p2/obdf/setup_dremio.py --dir /tmp/p2 --host dremio --probe
      exit 0
    fi
    docker compose exec -T central python /tmp/p2/obdf/setup_dremio.py --dir /tmp/p2 --host dremio
    # Ontop on Java 17 (Dockerfile.ontop) with the Dremio JDBC driver, the same ontology as HDN and the OBDF mapping.
    # (the Dremio driver does not work on Java 21: Netty needs a constructor that Java 21 changed)
    DRV=$(docker compose exec -T dremio sh -c 'ls /opt/dremio/jars/jdbc-driver/dremio-jdbc-driver-*.jar | head -1' | tr -d '\r')
    echo "dremio jdbc driver: $DRV"
    docker compose cp "dremio:$DRV" /tmp/dremio-jdbc.jar
    docker compose exec -T ep-obdf sh -c 'mkdir -p /obdf; [ -f /tmp/ontop.pid ] && kill $(cat /tmp/ontop.pid) 2>/dev/null; sleep 2; true'
    docker compose cp /tmp/dremio-jdbc.jar ep-obdf:/ontop/jdbc/dremio-jdbc.jar
    docker compose cp "$GEN/obdf/obdf.obda" ep-obdf:/obdf/obdf.obda
    docker compose cp "$GEN/ontology.ttl" ep-obdf:/obdf/ontology.ttl
    rm -f /tmp/dremio-jdbc.jar
    docker compose exec -T -e SUFFIX="$SUFFIX" ep-obdf sh -c 'cat > /tmp/obdf.properties <<EOP
jdbc.url = jdbc:dremio:direct=dremio:31010$SUFFIX
jdbc.driver = com.dremio.jdbc.Driver
jdbc.user = hdnadmin
jdbc.password = $DREMIO_PASSWORD
EOP
cd /ontop && ONTOP_JAVA_ARGS="--add-opens=java.base/java.nio=ALL-UNNAMED -Dio.netty.tryReflectionSetAccessible=true -Dcdjd.io.netty.tryReflectionSetAccessible=true -Xmx6g" setsid nohup ./ontop endpoint -m /obdf/obdf.obda -t /obdf/ontology.ttl -p /tmp/obdf.properties -x imports/catalog-v001.xml > /tmp/ontop-obdf.log 2>&1 &
echo $! > /tmp/ontop.pid'
    docker compose cp obdf/wait_ontop.py central:/tmp/wait_ontop.py
    docker compose exec -T central python /tmp/wait_ontop.py http://ep-obdf:8080 || { docker compose exec -T ep-obdf tail -40 /tmp/ontop-obdf.log; exit 1; }
    ;;
  *) echo "usage: obdf.sh build | probe FED SITES... | up FED SITES..."; exit 1 ;;
esac
