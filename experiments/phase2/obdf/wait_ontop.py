"""Wait until the OBDF Ontop answers a SPARQL query; print its answer to a count. Runs inside the central container."""
import json
import sys
import time
import urllib.parse
import urllib.request

url = sys.argv[1] + "/sparql"
for _ in range(120):
    try:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(
            {"query": "SELECT (COUNT(*) AS ?n) WHERE { ?s a ?c }"}).encode(),
            headers={"Accept": "application/sparql-results+json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            print("Ontop on Dremio: up; typed individuals:", json.loads(r.read())["results"]["bindings"][0]["n"]["value"])
        sys.exit(0)
    except Exception:   # noqa: BLE001
        time.sleep(3)
sys.exit("Ontop on Dremio did not answer")
