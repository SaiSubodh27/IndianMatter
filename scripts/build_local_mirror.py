"""P9 — Build a local SQLite mirror of external structure databases.

Downloads via official APIs only (respecting rate limits + licences):
- Materials Project (needs MP_API_KEY)
- JARVIS-DFT (jarvis-tools public dump)
- COD (open REST)
OQMD has no stable bulk dump API here — fetched per-formula on demand.

The DB is NOT committed (see .gitignore entry added by this project).
Structure:
    structures(source, source_id, reduced_formula, space_group, nsites,
               volume_per_atom, e_hull, is_experimental, cif_text)

Usage:
    python scripts/build_local_mirror.py --query Fe2O3 --limit 20
    python scripts/build_local_mirror.py --stats
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "cif_generator"))

DB_PATH = Path(os.environ.get("CIF_LOCAL_MIRROR", ROOT / "data" / "local_mirror.sqlite3"))
POLITE_DELAY_S = 1.0  # between remote calls


def _db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""CREATE TABLE IF NOT EXISTS structures(
        source TEXT, source_id TEXT, reduced_formula TEXT, space_group TEXT,
        nsites INTEGER, volume_per_atom REAL, e_hull REAL,
        is_experimental INTEGER, cif_text TEXT,
        PRIMARY KEY (source, source_id))""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rf ON structures(reduced_formula)")
    return conn


def _upsert(conn, source, source_id, struct, e_hull=None, experimental=None):
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
    try:
        sg = SpacegroupAnalyzer(struct, symprec=0.01).get_space_group_symbol()
    except Exception:
        sg = None
    conn.execute(
        "INSERT OR REPLACE INTO structures VALUES (?,?,?,?,?,?,?,?,?)",
        (source, source_id, struct.composition.reduced_formula, sg, len(struct),
         round(struct.volume / len(struct), 2), e_hull,
         int(experimental) if experimental is not None else None,
         struct.to(fmt="cif")),
    )


def fetch_materials_project(formula: str, limit: int, conn) -> int:
    from mp_api.client import MPRester
    key = os.environ.get("MP_API_KEY", "")
    if not key:
        print("MP_API_KEY not set — skipping MP source")
        return 0
    n = 0
    with MPRester(key) as mpr:
        docs = mpr.materials.summary.search(
            formula=formula, fields=["material_id", "structure", "energy_above_hull"])
        for d in (docs or [])[:limit]:
            _upsert(conn, "MP", str(d.material_id), d.structure,
                    e_hull=d.energy_above_hull, experimental=False)
            n += 1
            time.sleep(POLITE_DELAY_S)
    return n


def fetch_cod(formula: str, limit: int, conn) -> int:
    import requests
    r = requests.get(
        "https://www.crystallography.net/cod/result",
        params={"formula": formula, "format": "json", "limit": limit},
        timeout=30)
    n = 0
    for doc in r.json().get("results", [])[:limit]:
        try:
            from pymatgen.core import Structure
            struct = Structure.from_str(doc.get("cif", ""), fmt="cif")
            _upsert(conn, "COD", f"cod-{doc.get('id')}", struct,
                    experimental=doc.get("theoretical") in (0, None, False))
            n += 1
            time.sleep(POLITE_DELAY_S)
        except Exception as err:
            print(f"  COD {doc.get('id')}: skipped ({err})")
    return n


def fetch_jarvis(formula: str, limit: int, conn) -> int:
    try:
        from jarvis.db.figshare import data as jarvis_data  # noqa: F401
    except Exception:
        try:
            from jarvis.db.figshare import data as jarvis_data, get_jid_data
        except Exception:
            print("jarvis-tools not installed — skipping JARVIS source")
            return 0
    n = 0
    for d in jarvis_data():
        if d.get("formula", "").replace(" ", "") == formula.replace(" ", ""):
            try:
                from jarvis.core.atoms import Atoms
                from pymatgen.core import Structure
                a = Atoms.from_dict(d["atoms"])
                struct = Structure(lattice=a.lattice.matrix,
                                   species=a.elements,
                                   coords=a.coords, coords_are_cartesian=True)
                _upsert(conn, "JARVIS", d.get("jid", "unknown"), struct,
                        e_hull=d.get("ehull"), experimental=False)
                n += 1
                if n >= limit:
                    break
            except Exception as err:
                print(f"  JARVIS {d.get('jid')}: skipped ({err})")
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", type=str, default="", help="formula to fetch (e.g. Fe2O3)")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--stats", action="store_true")
    args = ap.parse_args()
    conn = _db()
    if args.stats or not args.query:
        for row in conn.execute(
                "SELECT source, COUNT(*) FROM structures GROUP BY source"):
            print(f"  {row[0]}: {row[1]} structures")
        print(f"DB: {DB_PATH} ({DB_PATH.stat().st_size / 1e6:.1f} MB)")
        return
    total = 0
    total += fetch_materials_project(args.query, args.limit, conn)
    total += fetch_cod(args.query, args.limit, conn)
    total += fetch_jarvis(args.query, args.limit, conn)
    conn.commit()
    print(f"stored {total} structures for '{args.query}' -> {DB_PATH}")


if __name__ == "__main__":
    main()
