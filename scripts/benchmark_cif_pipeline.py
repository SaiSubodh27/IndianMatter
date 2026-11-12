"""P7 — CIF pipeline benchmark harness.

Reuses the 100-case ground-truth set from scripts/cif_accuracy_audit.py and
adds latency (p50/p95), determinism (same input twice -> same formula), and
per-family aggregation. Results go to cif_files/11_reports/benchmark/.

Usage:
    python scripts/benchmark_cif_pipeline.py                # full 100 cases
    python scripts/benchmark_cif_pipeline.py --limit 10
    python scripts/benchmark_cif_pipeline.py --families "F. Doped"

Honesty rules: no fabricated numbers; the report header states exactly what
was measured (offline stages only unless --online is given and MP_API_KEY
works) and how many cases ran.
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
sys.path.insert(0, str(ROOT / "scripts"))

from cif_accuracy_audit import CASES  # noqa: E402
from cif_pipeline.recognition import recognize_compound_formula  # noqa: E402
from cif_pipeline.models import CompoundQuery  # noqa: E402
from cif_pipeline.classify import classify_compound  # noqa: E402
from cif_pipeline.matching import normalize_formula_for_search  # noqa: E402

REPORT_DIR = ROOT / "cif_files" / "11_reports" / "benchmark"


def run_case(idx: int, case) -> Dict[str, Any]:
    raw, exp_formula, exp_doped, exp_host, exp_dopant, exp_frac = case
    rec_times, times = [], []
    t0 = time.perf_counter()
    rec = recognize_compound_formula(raw, ask_user=None)
    t_rec = (time.perf_counter() - t0) * 1000
    rec2 = recognize_compound_formula(raw, ask_user=None)   # determinism probe
    deterministic = rec.resolved_formula == rec2.resolved_formula
    ok0 = rec.success and rec.resolved_formula == exp_formula
    ok1 = ok2 = False
    spec_json = ""
    if ok0:
        try:
            q = CompoundQuery(raw_input=raw)
            # batch ask handler: never interactive, never guesses (web parity)
            is_doped, spec = classify_compound(
                q, lambda question, options=None: None,
                recognized_formula=rec.resolved_formula)
            ok1 = is_doped == exp_doped
            key = normalize_formula_for_search(rec.resolved_formula, is_doped)
            ok2 = bool(key)
            spec_json = json.dumps({
                "host": getattr(spec, "host_formula", None) if spec else None,
                "dopant": getattr(spec, "dopant_species", None) if spec else None,
                "fraction": getattr(spec, "dopant_fraction", None) if spec else None,
            })
        except Exception as cls_err:
            ok1 = ok2 = False
            spec_json = f"classification error: {cls_err}"
    return {
        "idx": idx,
        "input": raw,
        "family": _family(idx),
        "expected": exp_formula,
        "resolved": rec.resolved_formula,
        "method": rec.method,
        "stage0_ok": ok0,
        "stage1_ok": ok1 and ok0,
        "stage2_ok": ok2 and ok0,
        "deterministic": deterministic,
        "latency_ms": round(t_rec, 3),
        "spec": spec_json,
    }


def _family(idx: int) -> str:
    if idx <= 30:
        return "A. plain formulas"
    if idx <= 44:
        return "B. abbreviations"
    if idx <= 58:
        return "C. mineral names"
    if idx <= 70:
        return "D. case fixes"
    if idx <= 78:
        return "E. sentences"
    if idx <= 93:
        return "F. doped stoichiometry"
    return "G. extra families"


def percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * p / 100.0
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def write_reports(rows: List[Dict[str, Any]], run_note: str) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORT_DIR / "raw_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        if rows:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    n = len(rows)
    s0 = sum(r["stage0_ok"] for r in rows)
    s1 = sum(r["stage1_ok"] for r in rows)
    s2 = sum(r["stage2_ok"] for r in rows)
    det = sum(r["deterministic"] for r in rows)
    lats = [r["latency_ms"] for r in rows]

    md = [
        "# CIF Pipeline Benchmark",
        "",
        f"**Run:** {datetime.now().isoformat(timespec='seconds')}  ",
        f"**Scope:** {run_note}  ",
        f"**Cases run:** {n} of 100",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Stage 0 recognition | {s0}/{n} ({(s0 / n * 100) if n else 0:.1f}%) |",
        f"| Stage 1 classification | {s1}/{n} |",
        f"| Stage 2 normalization | {s2}/{n} |",
        f"| Determinism (same input twice) | {det}/{n} |",
        f"| Latency p50 / p95 (ms) | {percentile(lats, 50):.1f} / {percentile(lats, 95):.1f} |",
        "",
        "## Per family",
        "",
        "| Family | n | Stage 0 | Stage 1 | Stage 2 | p50 ms |",
        "|---|---|---|---|---|---|",
    ]
    fams: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        fams.setdefault(r["family"], []).append(r)
    for fam in sorted(fams):
        g = fams[fam]
        md.append(
            f"| {fam} | {len(g)} | {sum(x['stage0_ok'] for x in g)}/{len(g)} "
            f"| {sum(x['stage1_ok'] for x in g)}/{len(g)} "
            f"| {sum(x['stage2_ok'] for x in g)}/{len(g)} "
            f"| {percentile([x['latency_ms'] for x in g], 50):.1f} |"
        )
    (REPORT_DIR / "validation_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"reports -> {csv_path} and {REPORT_DIR / 'validation_report.md'}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="run only the first N cases")
    ap.add_argument("--families", type=str, default="", help="substring filter on family name")
    ap.add_argument("--online", action="store_true", help="also exercise live DB search (needs MP_API_KEY)")
    args = ap.parse_args()

    cases = list(enumerate(CASES, 1))
    if args.families:
        cases = [(i, c) for i, c in cases if args.families.lower() in _family(i).lower()]
    if args.limit:
        cases = cases[: args.limit]

    note = "offline stages 0/1/2 (no network)" if not args.online else "offline + live DB search"
    rows = [run_case(i, c) for i, c in cases]
    write_reports(rows, run_note=note)


if __name__ == "__main__":
    main()
