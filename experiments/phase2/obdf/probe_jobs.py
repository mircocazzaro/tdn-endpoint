"""Probe: which Dremio REST endpoints tell how many rows/bytes the sources delivered for a job. Runs INSIDE the central container:
    python /tmp/probe_jobs.py
Runs one SPARQL query on the OBDF Ontop (a join of exploration wellbores and their operator), then prints, for the latest jobs,
every field whose name mentions records/bytes/rows/scan/input/output, from several candidate endpoints."""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

D = "http://dremio:9047"
PW = os.environ["DREMIO_PASSWORD"]


def call(method, path, body=None, token=None):
    req = urllib.request.Request(D + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"_dremio{token}" if token else "_dremionull"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:200]
    except Exception as e:   # noqa: BLE001
        return 0, str(e)[:200]


def interesting(o, path="", out=None):
    out = [] if out is None else out
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, (dict, list)):
                interesting(v, f"{path}.{k}", out)
            elif re.search(r"record|byte|row|scan|input|output|queryType|jobId|id$", k, re.I):
                out.append((f"{path}.{k}", v))
    elif isinstance(o, list):
        for i, v in enumerate(o[:3]):
            interesting(v, f"{path}[{i}]", out)
    return out


tok = call("POST", "/apiv2/login", {"userName": "hdnadmin", "password": PW})[1]["token"]
q = ("PREFIX : <http://sws.ifi.uio.no/vocab/npd-v2#> SELECT ?w ?c WHERE { ?w a :ExplorationWellbore ; :drillingOperatorCompany ?c }")
req = urllib.request.Request("http://ep-obdf:8080/sparql", data=urllib.parse.urlencode({"query": q}).encode(),
                             headers={"Accept": "application/sparql-results+json"})
print("ontop answer rows:", len(json.loads(urllib.request.urlopen(req, timeout=120).read())["results"]["bindings"]))
time.sleep(3)
for path in ["/apiv2/jobs-listing/v1.0?limit=4&sort=st&order=DESCENDING", "/apiv2/jobs?limit=4", "/api/v3/job"]:
    code, body = call("GET", path, token=tok)
    print("\n==", path, code)
    print(json.dumps(body)[:300] if code != 200 else "ok")
    if code == 200:
        for k, v in interesting(body)[:40]:
            print("  ", k, v)
        ids = [v for k, v in interesting(body) if k.endswith(".id") or k.endswith("jobId")][:2]
        for jid in ids[:1]:
            for p2 in [f"/api/v3/job/{jid}", f"/apiv2/job/{jid}/details?detailLevel=2&attempt=0", f"/apiv2/jobs/{jid}/details?detailLevel=2",
                       f"/apiv2/job/{jid}/summary?attempt=0"]:
                c2, b2 = call("GET", p2, token=tok)
                print("\n  ->", p2, c2)
                if c2 == 200:
                    for k, v in interesting(b2)[:40]:
                        print("     ", k, v)
                else:
                    print("     ", str(b2)[:200])
