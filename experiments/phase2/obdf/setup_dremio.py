"""Configure Dremio for OBDF. Runs INSIDE the central container (it reaches Dremio on the private network):

    python /tmp/p2/obdf/setup_dremio.py --dir /tmp/p2 --host dremio --probe          # the spike: sources only, prints the layout
    python /tmp/p2/obdf/setup_dremio.py --dir /tmp/p2 --host dremio                  # sources, space and union views

Expects the DuckDB file of each site at /obdf-db/site<S>.duckdb inside the Dremio container (see obdf.sh). Creates the
first (admin) user the first time, one DUCKDB source per site (``siteA``...), and the views of ``views.json``.
Uses only the standard library; the Dremio REST API is the one of version 24.
"""
import argparse
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--dir", required=True)
ap.add_argument("--host", default="dremio")
ap.add_argument("--probe", action="store_true", help="create the sources, print what Dremio sees, stop")
a = ap.parse_args()
URL = f"http://{a.host}:9047"
USER = "hdnadmin"
PASSWORD = os.environ["DREMIO_PASSWORD"]


def call(method, path, body=None, token=None, ok=(200, 201, 204)):
    req = urllib.request.Request(URL + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"_dremio{token}" if token else "_dremionull"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        if e.code in ok:
            return e.code, {}
        return e.code, {"error": raw[:600]}


def wait_up():
    for _ in range(120):
        try:
            urllib.request.urlopen(URL + "/apiv2/server_status", timeout=5)
            return
        except Exception:
            time.sleep(3)
    raise SystemExit("Dremio does not answer on port 9047")


wait_up()
code, resp = call("PUT", "/apiv2/bootstrap/firstuser", {"userName": USER, "firstName": "hdn", "lastName": "exp",
                                                        "email": "hdn@example.org", "createdAt": int(time.time() * 1000),
                                                        "password": PASSWORD})
print("first user:", code, "(409 = already there)" if code == 409 else resp.get("error", ""))
code, resp = call("POST", "/apiv2/login", {"userName": USER, "password": PASSWORD})
if code != 200:
    raise SystemExit(f"login failed: {code} {resp}")
TOKEN = resp["token"]


def sql(text, wait=True):
    code, resp = call("POST", "/api/v3/sql", {"sql": text}, TOKEN)
    if code != 200:
        raise SystemExit(f"sql refused ({code}): {resp}\n{text}")
    jid = resp["id"]
    while wait:
        _, j = call("GET", f"/api/v3/job/{jid}", token=TOKEN)
        if j.get("jobState") in ("COMPLETED", "FAILED", "CANCELED"):
            if j["jobState"] != "COMPLETED":
                raise SystemExit(f"job {j['jobState']}: {j.get('errorMessage')}\n{text}")
            return jid, j
        time.sleep(0.3)
    return jid, None


def rows(text, limit=500):
    jid, j = sql(text)
    _, r = call("GET", f"/api/v3/job/{jid}/results?limit={limit}", token=TOKEN)
    return r.get("rows", [])


fed = json.loads((Path(a.dir) / "obdf" / "views.json").read_text(encoding="utf-8"))
for s in fed["sites"]:
    cfg = {"entityType": "source", "name": f"site{s}", "type": "DUCKDB",
           "config": {"databaseFile": f"{fed.get('db_dir') or '/obdf-db'}/site{s}.duckdb", "fetchSize": 200, "maxIdleConns": 8, "idleTimeSec": 60},
           "metadataPolicy": {"authTTLMs": 86400000, "namesRefreshMs": 3600000, "datasetRefreshAfterMs": 3600000,
                              "datasetExpireAfterMs": 10800000, "datasetUpdateMode": "PREFETCH_QUERIED",
                              "deleteUnavailableDatasets": True, "autoPromoteDatasets": True}}
    code, resp = call("POST", "/api/v3/catalog", cfg, TOKEN, ok=(409,))
    print(f"source site{s}:", code, resp.get("error", "") if code not in (200, 201, 409) else "")
    if code not in (200, 201, 409):
        raise SystemExit("could not create the DuckDB source (is the connector installed? see GET /api/v3/catalog)")

tables = rows('SELECT TABLE_SCHEMA, TABLE_NAME FROM INFORMATION_SCHEMA."TABLES" '
              "WHERE TABLE_SCHEMA LIKE 'site%' ORDER BY 1, 2")
print("what Dremio sees:", tables)
if a.probe:
    for s in fed["sites"][:1]:
        t = next(iter(fed["views"]))
        sch = next((r["TABLE_SCHEMA"] for r in tables if r["TABLE_NAME"] == t and r["TABLE_SCHEMA"].startswith(f"site{s}")), None)
        if sch:
            print(f"probe select from {sch}.{t}:", rows(f'SELECT COUNT(*) AS n FROM "{sch.split(".")[0]}"'
                                                         + "".join(f'."{p}"' for p in sch.split(".")[1:]) + f'."{t}"'))
    raise SystemExit(0)

call("POST", "/api/v3/catalog", {"entityType": "space", "name": fed["schema"]}, TOKEN, ok=(409,))
for t, sites in fed["views"].items():
    parts = []
    for s in sites:
        row = next(r for r in tables if r["TABLE_NAME"].lower() == t.lower() and r["TABLE_SCHEMA"].split(".")[0] == f"site{s}")
        sch, actual = row["TABLE_SCHEMA"], row["TABLE_NAME"]
        path = ".".join(f'"{p}"' for p in sch.split(".")) + f'."{actual}"'
        parts.append(f"SELECT * FROM {path}")
    sql(f'CREATE OR REPLACE VIEW "{fed["schema"]}"."{t}" AS ' + " UNION ALL ".join(parts))
    n = rows(f'SELECT COUNT(*) AS n FROM "{fed["schema"]}"."{t}"')
    print(f"view {fed['schema']}.{t}: {' UNION ALL '.join(sites)} -> {n}")
