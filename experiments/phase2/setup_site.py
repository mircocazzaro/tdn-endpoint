"""Configure one endpoint with the generated files of a federation. Runs INSIDE the endpoint container:

    python /tmp/p2/setup_site.py --dir /tmp/p2/decisive --site A

Builds the site's DuckDB database, installs the mapping, the ontology, the catalog, the federation profile and the
disclosure level (the container has no level file, and without it the endpoint answers at L0, that is, refuses
everything), then starts Ontop and waits until it answers.
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--dir", required=True, help="directory with the generated files of the federation")
ap.add_argument("--site", required=True)
ap.add_argument("--level", default="6")
a = ap.parse_args()

APP = os.environ.get("HDN_APP", "/app")
os.chdir(APP)
sys.path.insert(0, APP)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "myproject.settings")
import django   # noqa: E402

django.setup()
import duckdb   # noqa: E402
from django.conf import settings   # noqa: E402

from myapp import ontology, ontop_process   # noqa: E402

src = Path(a.dir)
ontop_process.stop()

db = ontop_process.ONTOP_DIR / "mydatabase.duckdb"
for p in (db, Path(str(db) + ".wal")):
    p.unlink(missing_ok=True)
con = duckdb.connect(str(db))
for line in (src / f"site_{a.site}.sql").read_text(encoding="utf-8").splitlines():
    if line.strip():
        con.execute(line)
tables = {r[0]: con.execute(f"SELECT COUNT(*) FROM {r[0]}").fetchone()[0] for r in con.execute("SHOW TABLES").fetchall()}
con.close()

shutil.copy(src / f"site_{a.site}.obda", ontop_process.OBDA_FILE)
onto = ontology._dir()
onto.mkdir(parents=True, exist_ok=True)
shutil.copy(src / "ontology.ttl", onto / "active.ttl")
state = Path(settings.HDN_STATE_DIR)
state.mkdir(parents=True, exist_ok=True)
shutil.copy(src / "catalog.json", state / "catalog.json")
shutil.copy(src / "profile.json", state / "profile.json")

lc = duckdb.connect(settings.LEVEL_DB)
lc.execute("CREATE TABLE IF NOT EXISTS options (key TEXT PRIMARY KEY, value TEXT)")
lc.execute("INSERT OR REPLACE INTO options VALUES ('level', ?)", [f"L{a.level} - experiment"])
lc.close()

pid = ontop_process.start()
ready = ontop_process.wait_ready(180)
print(f"site {a.site}: duckdb {duckdb.__version__}, tables {tables}, level L{a.level}, ontop pid {pid}, ready={ready}")
if not ready:
    print(Path(ontop_process.CONSOLE_FILE).read_text(errors="replace")[-1500:])
    sys.exit(1)
