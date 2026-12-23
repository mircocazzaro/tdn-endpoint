"""Run cases through the engine (Node) in one batch and return its raw answers, in the order of the cases."""
import json
import subprocess
import tempfile
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "engine" / "runner.js"


def run_engine(cases, runner=None):
    """``cases``: list of dicts with id, federation, query, ontology. Returns the engine outputs as a list aligned with ``cases`` (ids may repeat)."""
    payload = [{"id": c["id"], "federation": c["federation"], "query": c["query"],
                "ontology": c.get("ontology", True)} for c in cases]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(payload, f)
        path = f.name
    try:
        p = subprocess.run(["node", str(runner or RUNNER), path], capture_output=True, encoding="utf-8", timeout=900)
    finally:
        Path(path).unlink(missing_ok=True)
    if p.returncode != 0:
        raise RuntimeError(f"engine runner failed: {p.stderr[:2000]}")
    out = json.loads(p.stdout)
    assert len(out) == len(cases)
    return out
