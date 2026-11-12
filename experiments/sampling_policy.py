"""P11 — Sampling-policy experiment harness (temperature/top_p/top_k).

Measures how generation policy affects structure VALIDITY (parse rate,
min-distance, occupancy, SG scatter) — NOT "accuracy" (no ground truth for
unseen compounds; never claim one).

Full spec run: 30 compounds x 5 policies x N samples. That is a LONG job
(hours on CPU) — start with a smoke test:
    python experiments/sampling_policy.py --smoke          # 2 cmpd x 2 pol x 2 samples
    python experiments/sampling_policy.py --limit 5 --samples 3

Honesty: every row records exactly what ran; unfinished cells are left out,
not interpolated.
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "cif_generator"))

from cif_pipeline.generate import generate_with_feedback_loop  # noqa: E402

RESULTS_DIR = ROOT / "experiments" / "results"

POLICIES = [
    {"name": "baseline_greedy", "temperature": 0.0, "top_p": 1.0, "top_k": None},
    {"name": "temp_0.3", "temperature": 0.3, "top_p": 0.95, "top_k": None},
    {"name": "temp_0.7", "temperature": 0.7, "top_p": 0.95, "top_k": None},
    {"name": "temp_1.0", "temperature": 1.0, "top_p": 0.95, "top_k": None},
    {"name": "temp_0.7_topk20", "temperature": 0.7, "top_p": 1.0, "top_k": 20},
]

DEFAULT_COMPOUNDS = [
    "LiFePO4", "CaTiO3", "MgAl2O4", "SrTiO3", "ZnFe2O4",
    "LaMnO3", "BaTiO3", "NiCo2O4", "Cu2O", "Y3Al5O12",
    # ... full spec: 30 compounds. Extend here for the real run.
]


def _quick_metrics(cif_text: str) -> Dict[str, Any]:
    """Parse + cheap validity metrics for one generated CIF (never raises)."""
    out: Dict[str, Any] = {"parses": False, "min_dist_A": None, "nsites": None}
    try:
        from pymatgen.core import Structure
        from cif_pipeline.symmetry_utils import sg_sweep
        s = Structure.from_str(cif_text, fmt="cif")
        out["parses"] = True
        out["nsites"] = len(s)
        dm = s.distance_matrix
        out["min_dist_A"] = round(float(dm.min()), 3) if len(s) > 1 else None
        sym, _n, amb = sg_sweep(s)
        out["sg"] = sym
        out["symmetry_ambiguous"] = amb
    except Exception as err:
        out["error"] = str(err)[:200]
    return out


def run_cell(compound: str, policy: Dict[str, Any], n_samples: int) -> List[Dict[str, Any]]:
    """Generate n_samples structures for one (compound, policy) cell.

    HONESTY NOTE: the nanoGPT sampler supports temperature + top_k only.
    top_p is NOT applied — rows record `top_p_applied: False` so the report
    never pretends a knob was exercised.
    """
    rows = []
    for i in range(n_samples):
        t0 = time.perf_counter()
        try:
            result = generate_with_feedback_loop(
                compound,                       # takes the formula string
                ask_user=None,
                temperature=policy["temperature"],
                top_k=policy["top_k"],
            )
            elapsed = time.perf_counter() - t0
            m = _quick_metrics(result.cif_string or "")
            m.update({
                "compound": compound, "policy": policy["name"],
                "sample": i + 1, "elapsed_s": round(elapsed, 1),
                "produced": bool(result.cif_string),
                "temperature_applied": True,
                "top_k_applied": policy["top_k"] is not None,
                "top_p_applied": False,   # sampler has no top_p — never faked
            })
        except Exception as err:
            m = {"compound": compound, "policy": policy["name"], "sample": i + 1,
                 "produced": False, "temperature_applied": True,
                 "top_k_applied": policy["top_k"] is not None,
                 "top_p_applied": False, "error": str(err)[:200]}
        rows.append(m)
    return rows


def aggregate(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Per (compound, policy): parse rate + metric spreads."""
    cells: Dict[tuple, List[Dict[str, Any]]] = {}
    for r in rows:
        cells.setdefault((r["compound"], r["policy"]), []).append(r)
    out = []
    for (c, p), g in sorted(cells.items()):
        produced = [r for r in g if r.get("produced")]
        parsed = [r for r in produced if r.get("parses")]
        sg_list = [r.get("sg") for r in parsed if r.get("sg")]
        out.append({
            "compound": c, "policy": p, "n": len(g),
            "produced": len(produced), "parsed": len(parsed),
            "parse_rate": round(len(parsed) / len(g), 2) if g else None,
            "min_dist_min": min((r["min_dist_A"] for r in parsed
                                 if r.get("min_dist_A") is not None), default=None),
            "sg_unique": ",".join(sorted(set(sg_list))) or None,
            "p50_elapsed_s": round(statistics.median([r["elapsed_s"] for r in produced]), 1)
            if produced else None,
        })
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--samples", type=int, default=3)
    args = ap.parse_args()

    compounds = DEFAULT_COMPOUNDS[:2] if args.smoke else DEFAULT_COMPOUNDS
    policies = POLICIES[:2] if args.smoke else POLICIES
    if args.limit:
        compounds = compounds[: args.limit]

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    all_rows: List[Dict[str, Any]] = []
    started = datetime.now().isoformat(timespec="seconds")
    for c in compounds:
        for p in policies:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] {c} x {p['name']} ...", flush=True)
            all_rows.extend(run_cell(c, p, args.samples))

    raw_csv = RESULTS_DIR / f"raw_{datetime.now():%Y%m%d_%H%M%S}.csv"
    with raw_csv.open("w", newline="", encoding="utf-8") as fh:
        keys = sorted({k for r in all_rows for k in r})
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(all_rows)

    agg = aggregate(all_rows)
    md = [
        "# Sampling-policy experiment",
        "",
        f"**Started:** {started}  ",
        f"**Cells run:** {len(agg)} (compounds x policies); samples per cell: {args.samples}",
        "",
        "Validity-only metrics: parse rate, min interatomic distance, SG spread.",
        "No accuracy claim is made — generated structures have no ground truth.",
        "",
        "| Compound | Policy | n | produced | parsed | parse_rate | min_dist_min | SG spread |",
        "|---|---|---|---|---|---|---|---|",
    ] + [
        f"| {a['compound']} | {a['policy']} | {a['n']} | {a['produced']} "
        f"| {a['parsed']} | {a['parse_rate']} | {a['min_dist_min']} | {a['sg_unique']} |"
        for a in agg
    ]
    (RESULTS_DIR / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"raw -> {raw_csv}\nsummary -> {RESULTS_DIR / 'report.md'}")


if __name__ == "__main__":
    main()
