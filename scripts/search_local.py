"""P9 — search_local.py companion: query the local SQLite mirror.

Used by search_external when env CIF_LOCAL_MIRROR points to the DB.
Example:
    python scripts/search_local.py Fe2O3
"""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "cif_generator"))


def query(reduced_formula: str, mirror_path: str = "") -> list[dict]:
    """Return mirror rows for a reduced formula (never raises)."""
    path = mirror_path or os.environ.get("CIF_LOCAL_MIRROR",
                                         str(ROOT / "data" / "local_mirror.sqlite3"))
    if not Path(path).exists():
        return []
    try:
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM structures WHERE reduced_formula = ?", (reduced_formula,)
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception as err:
        print(f"mirror read failed: {err}")
        return []


if __name__ == "__main__":
    rows = query(sys.argv[1] if len(sys.argv) > 1 else "")
    print(f"{len(rows)} local hits")
    for r in rows[:10]:
        print(f"  {r['source']}/{r['source_id']}: SG {r['space_group']}, "
              f"{r['nsites']} sites, e_hull {r['e_hull']}")
