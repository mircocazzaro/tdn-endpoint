"""Configure one endpoint with its share of the NPD federation. Runs INSIDE the endpoint container:

    python /tmp/npd/setup_site_npd.py --dir /tmp/npd/generated --site A --index 0 --copies 100

Builds ``/sitedb/site<S>.duckdb`` (the copies ``index*copies .. (index+1)*copies - 1`` of the real NPD database, see scale_npd.py) in
the volume the endpoint shares with Dremio, points Ontop at it (read-only), installs the real mapping and ontology, the catalog of
the benchmark queries and the federation profile, then starts Ontop and waits until it answers.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--dir", required=True, help="the generated NPD federation (mapping, ontology, catalog, profile)")
ap.add_argument("--site", required=True)
ap.add_argument("--index", type=int, required=True, help="position of the site: it holds the copies index*copies ..")
ap.add_argument("--copies", type=int, required=True)
ap.add_argument("--base", default="/sitedb/npd_x1.duckdb")
ap.add_argument("--schema", default="/sitedb/schema.json")
ap.add_argument("--level", default="6")
ap.add_argument("--memory", default="4GB", help="DuckDB memory limit of Ontop's connection")
ap.add_argument("--threads", default="4")
a = ap.parse_args()

APP = os.environ.get("HDN_APP", "/app")
os.chdir(APP)
sys.path.insert(0, APP)
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "myproject.settings")
import django   # noqa: E402

django.setup()
import duckdb   # noqa: E402
from django.conf import settings   # noqa: E402

import scale_npd   # noqa: E402
from myapp import ontology, ontop_process   # noqa: E402

src = Path(a.dir)
ontop_process.stop()

db = Path(f"/sitedb/site{a.site}.duckdb")
for p in (db, Path(str(db) + ".wal")):
    p.unlink(missing_ok=True)
info = scale_npd.scale(a.base, json.loads(Path(a.schema).read_text(encoding="utf-8")), (src / "mapping.obda").read_text(encoding="utf-8"),
                       db, a.copies, a.index * a.copies)
size = db.stat().st_size / 1e6

link = ontop_process.ONTOP_DIR / "mydatabase.duckdb"
link.unlink(missing_ok=True)
link.symlink_to(db)
ontop_process.PROPS_FILE.write_text(
    f"jdbc.url = jdbc:duckdb:{db}\njdbc.driver = org.duckdb.DuckDBDriver\njdbc.property.duckdb.read_only = true\n"
    f"jdbc.property.memory_limit = {a.memory}\njdbc.property.threads = {a.threads}\n", encoding="utf-8")
ontop_process.OBDA_FILE.write_text((src / "mapping.obda").read_text(encoding="utf-8"), encoding="utf-8")
onto = ontology._dir()
onto.mkdir(parents=True, exist_ok=True)
(onto / "active.ttl").write_text((src / "ontology.ttl").read_text(encoding="utf-8"), encoding="utf-8")
state = Path(settings.HDN_STATE_DIR)
state.mkdir(parents=True, exist_ok=True)
for name in ("catalog.json", "profile.json"):
    (state / name).write_text((src / name).read_text(encoding="utf-8"), encoding="utf-8")

lc = duckdb.connect(settings.LEVEL_DB)
lc.execute("CREATE TABLE IF NOT EXISTS options (key TEXT PRIMARY KEY, value TEXT)")
lc.execute("INSERT OR REPLACE INTO options VALUES ('level', ?)", [f"L{a.level} - experiment"])
lc.close()

pid = ontop_process.start()
ready = ontop_process.wait_ready(900)
print(f"site {a.site}: copies {a.index * a.copies}..{(a.index + 1) * a.copies - 1}, {info['rows']} rows, {size:.0f} MB, ontop pid {pid}, ready={ready}")
if not ready:
    print(Path(ontop_process.CONSOLE_FILE).read_text(errors="replace")[-2500:])
    sys.exit(1)
