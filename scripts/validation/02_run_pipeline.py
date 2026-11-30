"""02_run_pipeline.py — execute validation modes A-F (G/H optional) via the API.

Modes (brief PART E):
  A   retrieval control: 40 undoped cases x {cold, warm}, DB search on, seed 0
  B   leave-out generation: 40 undoped x seeds {0,1,2}, disable_db_search=true
  C   doped: D01-D12 through both routes (generate / doped-cif), K=3 ordered
      configs where the route supports it, VCA output saved
  C2  representations: D03/D06/D12 x {vca, enumeration, sqs, ewald_mc} (route A)
  D   polymorph recall@k on the star cases, polymorph_policy=ask (never picks)
  E   cache: 10 cases x 2 identical runs; run 2 must make 0 external calls
  F   recognition/classification: R01-R12 through /api/parse-formula
  G   optional property hand-off: skipped unless the endpoint exists
  H   optional defect hand-off: skipped unless 20 defect CIFs are available

Outputs exactly as brief PART E.3 under cif_validation/01_pipeline_outputs/.
Every request payload is saved next to its response; retries are logged to
cif_validation/06_logs/retries.jsonl. Exit code is non-zero only for
infrastructure failure (server unreachable), not for scientific failures.

Usage:
  python scripts/validation/02_run_pipeline.py --mode A [--cases U01,U02]
      [--families F1] [--seeds 0,1,2] [--limit N] [--resume] [--no-gpu]
      [--base-url http://127.0.0.1:8000] [--log-level INFO]
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "cif_validation"
RUNS = OUT / "01_pipeline_outputs"
LOG_DIR = OUT / "06_logs"
CONFIG = OUT / "config"

# Generation budget used for every mode that can fall through to generation.
# The pipeline/webapp defaults (5 iterations x 25 samples) cost ~47 s per
# sample on this CPU-only machine (measured: 2 samples, 1 iteration = 94 s),
# i.e. ~98 min for one run and ~196 h for Mode B's 120 runs. A documented,
# uniform budget is used instead; it is recorded in every request.json and in
# the report, together with the measured default-cost extrapolation.
MAX_ITERATIONS = 2
SAMPLES_PER_ITERATION = 3
DEFAULT_MAX_ITERATIONS = 5     # pipeline defaults, for the extrapolation only
DEFAULT_SAMPLES_PER_ITERATION = 25
MEASURED_S_PER_SAMPLE = 47     # 2026-11-25, Li2O, 2 samples x 1 iteration = 94 s

# Route B parameters derived from brief PART D.2 + the request formula
# stoichiometry. Fraction = dopant / (dopant + replaced host amount).
ROUTE_B = {
    "D01": dict(host_formula="Li7La3Zr2O12", dopant_element="Ta",
                dopant_fraction=0.25, host_site_species="Zr",
                note="Ta0.5 of (Zr1.5+Ta0.5)=2 B-sites"),
    "D02": dict(host_formula="Li7La3Zr2O12", dopant_element="Al",
                dopant_fraction=0.0385, host_site_species="Li",
                note="Al0.25 of (Li6.25+Al0.25)=6.5 Li sites (tiny x)"),
    "D03": dict(host_formula="CeO2", dopant_element="Sm",
                dopant_fraction=0.2, host_site_species="Ce",
                note="Sm0.2 of (Ce0.8+Sm0.2)=1 Ce site"),
    "D04": dict(host_formula="ZrO2", dopant_element="Y",
                dopant_fraction=0.08, host_site_species="Zr",
                note="Y0.08 of 1 Zr site"),
    "D05": dict(host_formula="ZnO", dopant_element="Al",
                dopant_fraction=0.03, host_site_species="Zn",
                note="Al0.03 of 1 Zn site"),
    "D06": dict(host_formula="BaTiO3", dopant_element="Sr",
                dopant_fraction=0.5, host_site_species="Ba",
                note="Sr0.5 of (Ba0.5+Sr0.5)=1 A-site"),
    "D07": dict(host_formula="LaMnO3", dopant_element="Sr",
                dopant_fraction=0.3, host_site_species="La",
                note="Sr0.3 of 1 La site"),
    "D08": dict(host_formula="LiMn2O4", dopant_element="Ni",
                dopant_fraction=0.25, host_site_species="Mn",
                note="Ni0.5 of 2 Mn sites"),
    "D09": dict(host_formula="CoFe2O4", dopant_element="Zn",
                dopant_fraction=0.5, host_site_species="Co",
                note="Zn0.5 of the 1 A-site (Co0.5+Zn0.5)"),
    "D10": dict(host_formula="LiTi2(PO4)3", dopant_element="Al",
                dopant_fraction=0.15, host_site_species="Ti",
                note="Al0.3 of 2 Ti sites"),
    "D11": dict(host_formula="LiCoO2", dopant_element="Ni",
                dopant_fraction=0.3333, host_site_species="Co",
                co_dopants=[{"element": "Mn", "amount": 0.3333}],
                note="Ni1/3 and Mn1/3 on the single Co site"),
    "D12": dict(host_formula="TiO2", dopant_element="Nb",
                dopant_fraction=0.05, host_site_species="Ti",
                note="Nb0.05 of 1 Ti site"),
}

C2_CASES = ["D03", "D06", "D12"]
C2_REPS = ["vca", "enumeration", "sqs", "ewald_mc"]
MODE_E_CASES = ["U01", "U07", "U11", "U16", "U21", "U26", "U31", "U36",
                "D03", "D06"]

log = logging.getLogger("run_pipeline")


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
class RetryLog:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def add(self, **kw) -> None:
        kw.setdefault("ts", datetime.now().isoformat(timespec="seconds"))
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(kw, ensure_ascii=False) + "\n")
        log.warning("retry: %s", kw)


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False),
                    encoding="utf-8")


def load_case_tables() -> tuple[List[Dict[str, str]], List[Dict[str, str]],
                                List[Dict[str, str]]]:
    with (CONFIG / "cases_undoped_40.csv").open(encoding="utf-8") as fh:
        undoped = list(csv.DictReader(fh))
    with (CONFIG / "cases_doped_12.csv").open(encoding="utf-8") as fh:
        doped = list(csv.DictReader(fh))
    with (CONFIG / "cases_recognition_12.csv").open(encoding="utf-8") as fh:
        recognition = list(csv.DictReader(fh))
    return undoped, doped, recognition


class API:
    def __init__(self, base_url: str, retry_log: RetryLog, timeout: int = 1800):
        self.base_url = base_url.rstrip("/")
        self.retry_log = retry_log
        self.timeout = timeout

    def health(self) -> Dict[str, Any]:
        import requests
        r = requests.get(f"{self.base_url}/api/health", timeout=120)
        r.raise_for_status()
        return r.json()

    def post(self, path: str, payload: Dict[str, Any],
             timeout: Optional[int] = None) -> Dict[str, Any]:
        import requests
        timeout = timeout or self.timeout
        last_err = None
        for attempt in range(2):
            t0 = time.perf_counter()
            try:
                r = requests.post(f"{self.base_url}{path}", json=payload,
                                  timeout=timeout)
                elapsed = round(time.perf_counter() - t0, 3)
                try:
                    body = r.json()
                except Exception:                    # noqa: BLE001
                    body = {"_non_json_body": r.text[:2000]}
                return {"http_status": r.status_code, "body": body,
                        "wall_s": elapsed, "path": path,
                        "timeout_s": timeout,
                        "attempt": attempt + 1}
            except Exception as exc:                 # noqa: BLE001
                elapsed = round(time.perf_counter() - t0, 3)
                last_err = exc
                self.retry_log.add(service="api", path=path,
                                   payload_keys=sorted(payload),
                                   attempt=attempt + 1, wall_s=elapsed,
                                   error=f"{type(exc).__name__}: {exc}"[:300])
                if attempt == 0:
                    continue
        raise RuntimeError(f"API call {path} failed: {last_err}")


def bounded_post(api: "API", path: str, payload: Dict[str, Any],
                 timeout_s: int) -> Dict[str, Any]:
    """POST in a killable child process.

    `requests`' own timeout did not fire on the 2026-11-29 U11 clarification
    request (the socket stayed open for 12 h), so the child is killed at a hard
    wall-clock deadline. Returns the same shape as API.post, or {"error": ...}.
    """
    helper = ROOT / "scripts" / "validation" / "_http_post_once.py"
    cmd = [sys.executable, str(helper), api.base_url, path,
           json.dumps(payload), str(timeout_s)]
    meta = {"path": path, "attempt": 1, "timeout_s": timeout_s}
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", timeout=timeout_s + 30)
    except subprocess.TimeoutExpired:
        return {**meta, "error": f"hard client timeout after {timeout_s}s"}
    if p.returncode != 0:
        err = (p.stderr or p.stdout or "child exited non-zero").strip()
        return {**meta, "error": err[-400:]}
    try:
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:                              # noqa: BLE001
        return {**meta, "error": f"unparsable child output: {p.stdout[:300]}"}
    res.setdefault("wall_s", None)
    res.update(meta)
    return res


def save_run(run_dir: Path, request: Dict[str, Any],
             reply: Dict[str, Any]) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    write_json(run_dir / "request.json", request)
    write_json(run_dir / "output.json", reply)
    write_json(run_dir / "trace.json", {
        "http_status": reply.get("http_status"),
        "wall_s": reply.get("wall_s"),
        "path": reply.get("path"),
        "attempt": reply.get("attempt"),
        "trace": (reply.get("body") or {}).get("trace"),
    })
    cif = (reply.get("body") or {}).get("cif_string")
    if cif:
        (run_dir / "generated.cif").write_text(cif, encoding="utf-8")
    raw = (reply.get("body") or {}).get("raw_cif_string")
    if raw:
        (run_dir / "raw_cif.cif").write_text(raw, encoding="utf-8")
    vca = (reply.get("body") or {}).get("vca_cif_string")
    if vca:
        (run_dir / "vca.cif").write_text(vca, encoding="utf-8")


def brief(reply: Dict[str, Any]) -> str:
    b = reply.get("body") or {}
    return (f"HTTP {reply.get('http_status')} src={b.get('source')} "
            f"ok={b.get('success')} wall={reply.get('wall_s')}s")


def selected(rows: List[Dict[str, str]], cases: set, families: set,
             limit: int) -> List[Dict[str, str]]:
    out = []
    for row in rows:
        if cases and row["case_id"] not in cases:
            continue
        if families and row.get("family") not in families:
            continue
        out.append(row)
    return out[:limit] if limit else out


# --------------------------------------------------------------------------
# modes
# --------------------------------------------------------------------------
def mode_A(api: API, undoped, cases, families, limit, resume, seeds):
    log.info("=== Mode A: retrieval control (DB on, cold + warm) ===")
    rows = selected(undoped, cases, families, limit)
    rows.sort(key=lambda r: r["case_id"])
    results = []
    for row in rows:
        cid, fam = row["case_id"], row["family"]
        payload = {
            "formula": row["formula"],
            "max_iterations": MAX_ITERATIONS,
            "samples_per_iteration": SAMPLES_PER_ITERATION,
            "disable_db_search": False,
            "seed": 0,
            # Mode A measures the retrieval path + cache. With the default "ask"
            # policy every multi-polymorph compound returns ambiguous (and is
            # never cached), which would make the cache control untestable;
            # ambiguity itself is measured in Mode D, which keeps "ask".
            "polymorph_policy": "lowest_ehull",
        }
        for tag in ("cold", "warm"):
            run_dir = RUNS / "modeA_db_on" / fam / cid / tag
            if resume and (run_dir / "output.json").exists():
                log.info("%s %s: skip (resume)", cid, tag)
                continue
            if tag == "warm":
                time.sleep(0.5)
            reply = api.post("/api/generate", payload)
            save_run(run_dir, payload, reply)
            b = reply.get("body") or {}
            trace = b.get("trace") or []
            cache_hit = any(
                isinstance(s, dict) and s.get("step") == "S5_cache"
                and s.get("status") == "ok"
                and (s.get("data") or {}).get("hit") is True
                for s in trace)
            cfgs = b.get("candidate_matches") or []
            if cfgs:
                cdir = run_dir / "candidates"
                cdir.mkdir(exist_ok=True)
                for i, c in enumerate(cfgs):
                    text = (c or {}).get("cif_string")
                    if not text and isinstance(c, dict):
                        st = c.get("structure")
                        text = st.get("cif") if isinstance(st, dict) else None
                    if text:
                        (cdir / f"cand{i}.cif").write_text(text, encoding="utf-8")
            results.append({
                "case_id": cid, "family": fam, "tag": tag,
                "source": b.get("source"), "success": b.get("success"),
                "wall_s": reply.get("wall_s"), "cache_hit": cache_hit,
                "n_candidates": len(cfgs),
                "cif_returned": bool(b.get("cif_string")),
                "http_status": reply.get("http_status"),
            })
            log.info("A %s %s: %s", cid, tag, brief(reply))
    prev_path = LOG_DIR / "modeA_summary.json"
    merged = list(results)
    if prev_path.exists():
        try:
            prev = json.loads(prev_path.read_text(encoding="utf-8")) or []
            seen = {(r.get("case_id"), r.get("tag")) for r in results}
            merged = [r for r in prev
                      if (r.get("case_id"), r.get("tag")) not in seen] + results
        except Exception:                              # noqa: BLE001
            pass
    write_json(prev_path, merged)
    return results


def mode_B(api: API, undoped, cases, families, limit, resume, seeds):
    log.info("=== Mode B: leave-out generation (DB off, seeds %s) ===", seeds)
    rows = selected(undoped, cases, families, limit)
    rows.sort(key=lambda r: r["case_id"])
    results = []
    t_start = time.perf_counter()
    timed: List[float] = []
    for row in rows:
        cid, fam = row["case_id"], row["family"]
        for seed in seeds:
            run_dir = RUNS / "modeB_leaveout" / fam / cid / f"seed{seed}"
            if resume and (run_dir / "output.json").exists():
                log.info("%s seed%d: skip (resume)", cid, seed)
                continue
            payload = {
                "formula": row["formula"],
                "max_iterations": MAX_ITERATIONS,
                "samples_per_iteration": SAMPLES_PER_ITERATION,
                "disable_db_search": True,
                "seed": int(seed),
            }
            reply = api.post("/api/generate", payload)
            save_run(run_dir, payload, reply)
            b = reply.get("body") or {}
            cfg = b.get("enumerated_configs") or []
            if cfg:
                cdir = run_dir / "candidates"
                cdir.mkdir(exist_ok=True)
                for i, c in enumerate(cfg):
                    (cdir / f"cfg{i}.cif").write_text(c["cif_string"],
                                                      encoding="utf-8")
            results.append({
                "case_id": cid, "family": fam, "seed": int(seed),
                "source": b.get("source"), "success": b.get("success"),
                "wall_s": reply.get("wall_s"),
                "error_code": next((s.get("code") for s in reversed(
                    b.get("trace") or []) if isinstance(s, dict) and s.get("code")),
                    None),
                "http_status": reply.get("http_status"),
            })
            timed.append(reply.get("wall_s") or 0.0)
            log.info("B %s seed%d: %s", cid, seed, brief(reply))
            if len(timed) == 5:
                per = sum(timed) / 5.0
                remaining = max(0, len(rows) * len(seeds) - 5)
                write_json(LOG_DIR / "modeB_timing.json", {
                    "first_5_wall_s": timed,
                    "mean_first_5_wall_s": round(per, 2),
                    "extrapolated_total_wall_s": round(per * len(rows) * len(seeds), 1),
                    "extrapolated_remaining_wall_s": round(per * remaining, 1),
                    "n_runs_total": len(rows) * len(seeds),
                    "budget": {"max_iterations": MAX_ITERATIONS,
                               "samples_per_iteration": SAMPLES_PER_ITERATION},
                    "webapp_default_budget": {
                        "max_iterations": DEFAULT_MAX_ITERATIONS,
                        "samples_per_iteration": DEFAULT_SAMPLES_PER_ITERATION},
                    "default_budget_extrapolated_total_wall_s": round(
                        MEASURED_S_PER_SAMPLE
                        * DEFAULT_MAX_ITERATIONS
                        * DEFAULT_SAMPLES_PER_ITERATION * 120, 1),
                    "note": "wall time of the first five Mode B runs only; "
                            "extrapolation assumes the same mean for the rest. "
                            "The default-budget figure is an analytic "
                            "extrapolation from the measured 47 s/sample, not a "
                            "measured run.",
                })
    write_json(LOG_DIR / "modeB_summary.json", {
        "total_wall_s": round(time.perf_counter() - t_start, 1),
        "runs": results,
    })
    return results


def mode_C(api: API, doped, cases, resume):
    log.info("=== Mode C: doped, both routes ===")
    rows = [r for r in doped if not cases or r["case_id"] in cases]
    results = []
    for row in rows:
        cid = row["case_id"]
        # route A: /api/generate on the doped request formula
        run_dir = RUNS / "modeC_doped" / cid / "route_generate"
        if resume and (run_dir / "output.json").exists():
            log.info("C %s route_generate: skip (resume)", cid)
        else:
            payload = {
                "formula": row["request_formula"],
                "ordered_output": True,
                "n_configs": 3,
                "seed": 0,
                "max_iterations": MAX_ITERATIONS,
                "samples_per_iteration": SAMPLES_PER_ITERATION,
            }
            reply = bounded_post(api, "/api/generate", payload, 1500)
            save_run(run_dir, payload, reply)
            b = reply.get("body") or {}
            cfgs = b.get("enumerated_configs") or []
            if cfgs:
                for i, c in enumerate(cfgs[:3]):
                    (run_dir / f"cfg{i}.cif").write_text(c["cif_string"],
                                                         encoding="utf-8")
            vca = b.get("vca_cif_string") or (
                b.get("cif_string") if b.get("is_ordered") is False else None)
            if vca:
                (run_dir / "vca.cif").write_text(vca, encoding="utf-8")
            results.append({"case_id": cid, "route": "route_generate",
                            "source": b.get("source"),
                            "n_configs": len(cfgs),
                            "representation": b.get("representation"),
                            "wall_s": reply.get("wall_s"),
                            "http_status": reply.get("http_status")})
            log.info("C %s route_generate: %s cfgs=%d", cid, brief(reply), len(cfgs))

        # route B: /api/doped-cif
        run_dir = RUNS / "modeC_doped" / cid / "route_dopedcif"
        if resume and (run_dir / "output.json").exists():
            log.info("C %s route_dopedcif: skip (resume)", cid)
            continue
        params = ROUTE_B[cid]
        payload = {
            "host_formula": params["host_formula"],
            "dopant_element": params["dopant_element"],
            "dopant_fraction": params["dopant_fraction"],
            "host_site_species": params["host_site_species"],
            "co_dopants": params.get("co_dopants", []),
            "relax": True,
            "seed": 0,
            "max_atoms": 560,
            "technique": "ordered",
        }
        reply = bounded_post(api, "/api/doped-cif", payload, 1500)
        save_run(run_dir, payload, reply)
        b = reply.get("body") or {}
        cifs = b.get("cifs") or []
        for i, cif in enumerate(cifs[:3]):
            (run_dir / f"cfg{i}.cif").write_text(cif, encoding="utf-8")
        best = b.get("best_cif")
        if best:
            (run_dir / "best.cif").write_text(best, encoding="utf-8")
        results.append({
            "case_id": cid, "route": "route_dopedcif",
            "status": b.get("status"), "n_configs": len(cifs),
            "representation": b.get("representation"),
            "wall_s": reply.get("wall_s"),
            "http_status": reply.get("http_status"),
            "route_b_params": {k: params[k] for k in
                               ("host_formula", "dopant_element",
                                "dopant_fraction", "host_site_species")},
            "route_b_note": params.get("note"),
        })
        log.info("C %s route_dopedcif: HTTP %s status=%s cfgs=%d",
                 cid, reply.get("http_status"), b.get("status"), len(cifs))
    write_json(LOG_DIR / "modeC_summary.json", results)
    return results


def mode_C2(api: API, doped, cases, resume, seeds):
    """Representation sweep, both API routes.

    Route A (`/api/generate` + representation) only reaches the sweep after the
    doping branch; route B (`/api/doped-cif` + representation) builds the
    representation directly from the host. Both are attempted so the report can
    state which route can actually produce the representations for each case.
    """
    log.info("=== Mode C2: representation sweep (routes A and B) ===")
    want = cases or set(C2_CASES)
    rows = [r for r in doped if r["case_id"] in want]
    results = []
    for row in rows:
        cid = row["case_id"]
        for rep in C2_REPS:
            # --- route A ---
            run_dir = RUNS / "modeC2_representations" / cid / rep / "routeA"
            if resume and (run_dir / "output.json").exists():
                log.info("C2 %s %s routeA: skip (resume)", cid, rep)
            else:
                payload = {
                    "formula": row["request_formula"],
                    "ordered_output": True,
                    "representation": rep,
                    "seed": 0,
                    "max_iterations": MAX_ITERATIONS,
                    "samples_per_iteration": SAMPLES_PER_ITERATION,
                }
                reply = bounded_post(api, "/api/generate", payload, 1500)
                save_run(run_dir, payload, reply)
                b = reply.get("body") or {}
                cfgs = b.get("enumerated_configs") or []
                for i, c in enumerate(cfgs[:3]):
                    (run_dir / f"cfg{i}.cif").write_text(c["cif_string"],
                                                         encoding="utf-8")
                results.append({
                    "case_id": cid, "representation": rep, "route": "A",
                    "source": b.get("source"), "success": b.get("success"),
                    "n_configs": len(cfgs),
                    "relaxation_skipped": b.get("relaxation_skipped"),
                    "wall_s": reply.get("wall_s"),
                    "http_status": reply.get("http_status"),
                    "notes": str(b.get("notes"))[:300],
                    "error_code": next((s.get("code") for s in reversed(
                        b.get("trace") or []) if isinstance(s, dict) and s.get("code")),
                        None),
                })
                log.info("C2 %s %s routeA: %s cfgs=%d", cid, rep, brief(reply),
                         len(cfgs))

            # --- route B ---
            run_dir = RUNS / "modeC2_representations" / cid / rep / "routeB"
            if resume and (run_dir / "output.json").exists():
                log.info("C2 %s %s routeB: skip (resume)", cid, rep)
                continue
            params = ROUTE_B[cid]
            payload = {
                "host_formula": params["host_formula"],
                "dopant_element": params["dopant_element"],
                "dopant_fraction": params["dopant_fraction"],
                "host_site_species": params["host_site_species"],
                "co_dopants": params.get("co_dopants", []),
                "representation": rep,
                "relax": False,      # construction-only comparison (recorded)
                "seed": 0,
                "max_atoms": 560,
            }
            reply = bounded_post(api, "/api/doped-cif", payload, 1500)
            save_run(run_dir, payload, reply)
            b = reply.get("body") or {}
            cifs = b.get("cifs") or []
            for i, cif in enumerate(cifs[:3]):
                (run_dir / f"cfg{i}.cif").write_text(cif, encoding="utf-8")
            best = b.get("best_cif")
            if best:
                (run_dir / "best.cif").write_text(best, encoding="utf-8")
            results.append({
                "case_id": cid, "representation": rep, "route": "B",
                "status": b.get("status"),
                "n_configs": len(cifs),
                "representation_echo": b.get("representation"),
                "wall_s": reply.get("wall_s"),
                "http_status": reply.get("http_status"),
                "notes": str(b.get("notes"))[:300],
                "warnings": str(b.get("warnings"))[:300],
            })
            log.info("C2 %s %s routeB: HTTP %s status=%s cfgs=%d", cid, rep,
                     reply.get("http_status"), b.get("status"), len(cifs))
    write_json(LOG_DIR / "modeC2_summary.json", results)
    return results


def _sg_number_from_cif(cif_text: str) -> Optional[int]:
    try:
        from pymatgen.core import Structure
        from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
        st = Structure.from_str(cif_text, fmt="cif")
        return SpacegroupAnalyzer(st, symprec=0.01).get_space_group_number()
    except Exception:                                # noqa: BLE001
        return None


def mode_D(api: API, undoped, cases, families, limit, resume):
    log.info("=== Mode D: polymorph recall@k (polymorph_policy=ask) ===")
    star = [r for r in undoped if r["polymorph_star"] == "*"]
    rows = selected(star, cases, families, limit)
    rows.sort(key=lambda r: r["case_id"])
    results = []
    for row in rows:
        cid = row["case_id"]
        out = RUNS / "modeD_polymorph" / cid / "candidates.json"
        if resume and out.exists():
            log.info("D %s: skip (resume)", cid)
            continue
        target = None
        poly_file = OUT / "02_reference_mp" / cid / "reference_polymorphs.json"
        if poly_file.exists():
            poly = json.loads(poly_file.read_text(encoding="utf-8"))
            tg = next((g for g in poly["groups"] if g["is_target"]), None)
            target = tg["sg_number"] if tg else None
        payload = {
            "formula": row["formula"],
            "polymorph_policy": "ask",
            "disable_db_search": False,
            # bounded fallback: recall is scored on the DB candidate list, so a
            # case with no DB hit must not trigger a 98-minute default-budget
            # generation loop
            "max_iterations": 1,
            "samples_per_iteration": 2,
            "seed": 0,
        }
        reply = bounded_post(api, "/api/generate", payload, 900)
        if reply.get("error"):
            log.warning("D %s: API call failed: %s", cid, reply["error"])
            write_json(out, {
                "case_id": cid, "formula": row["formula"],
                "error": str(reply["error"])[:500],
                "note": "API call did not return within the hard client "
                        "timeout; scored as no candidates, not as a negative "
                        "result about polymorph recall",
            })
            results.append({"case_id": cid, "target_sg": target,
                            "n_candidates": 0, "error": str(reply["error"])[:200]})
            continue
        b = reply.get("body") or {}
        cands = b.get("candidate_matches") or []
        ranked = []
        for i, c in enumerate(cands):
            sg = _sg_number_from_cif(c.get("cif_string") or "")
            ranked.append({
                "rank": i + 1, "source": c.get("source"),
                "record_id": c.get("record_id"),
                "formula": c.get("formula"),
                "space_group": c.get("space_group"),
                "sg_number": sg,
                "e_hull_eV_atom": c.get("e_hull_eV_atom"),
                "is_theoretical": c.get("is_theoretical"),
            })
        recall = {}
        for k in (1, 3, 5, 10):
            recall[f"at_{k}"] = (target is not None
                                 and any(r["sg_number"] == target
                                         for r in ranked[:k]))
        recall["at_all"] = (target is not None
                            and any(r["sg_number"] == target for r in ranked))
        write_json(out, {
            "case_id": cid, "formula": row["formula"],
            "target_sg_hint": row["target_sg_hint"] or None,
            "target_sg_from_reference": target,
            "question_surfaced": str(b.get("notes"))[:800],
            "n_candidates": len(ranked),
            "candidates": ranked,
            "recall": recall,
            "wall_s": reply.get("wall_s"),
            "http_status": reply.get("http_status"),
            "note": "single-request API: the ask handler never answers a "
                    "clarification, so the pipeline's surfaced candidate list "
                    "is scored as recall@k of the target polymorph",
        })
        results.append({"case_id": cid, "target_sg": target,
                        "n_candidates": len(ranked), **recall})
        log.info("D %s: %d candidates, target sg=%s, recall@5=%s",
                 cid, len(ranked), target, recall["at_5"])
    write_json(LOG_DIR / "modeD_summary.json", results)
    return results


def mode_E(api: API, undoped, doped, cases, limit, resume):
    log.info("=== Mode E: cache / zero external calls on rerun ===")
    by_id = {r["case_id"]: ("undoped", r) for r in undoped}
    by_id.update({r["case_id"]: ("doped", r) for r in doped})
    want = cases or MODE_E_CASES
    results = []
    for cid in want:
        if cid not in by_id:
            continue
        kind, row = by_id[cid]
        formula = row["formula"] if kind == "undoped" else row["request_formula"]
        payload = {
            "formula": formula,
            "max_iterations": MAX_ITERATIONS,
            "samples_per_iteration": SAMPLES_PER_ITERATION,
            "disable_db_search": False,
            # a cacheable answer is needed for the rerun to be a hit; "ask"
            # would return ambiguous (uncached) results for multi-polymorph
            # compounds and make Mode E measure the wrong thing
            "polymorph_policy": "lowest_ehull",
            # seed 1 keeps Mode E on its own cache keys: Mode A uses seed 0,
            # so run1 here is a genuinely cold run and run2 the hit.
            "seed": 1,
        }
        base = RUNS / "modeE_cache" / cid
        replies = {}
        for run_no in (1, 2):
            f = base / f"run{run_no}.json"
            if resume and f.exists():
                replies[run_no] = json.loads(f.read_text(encoding="utf-8"))
                log.info("E %s run%d: skip (resume)", cid, run_no)
                continue
            reply = api.post("/api/generate", payload, timeout=1800)
            save_run(base / f"run{run_no}", payload, reply)
            replies[run_no] = reply
            write_json(f, {"path": reply.get("path"),
                           "http_status": reply.get("http_status"),
                           "wall_s": reply.get("wall_s"),
                           "body": reply.get("body")})
            log.info("E %s run%d: %s", cid, run_no, brief(reply))

        def cache_hit(reply):
            for s in reversed((reply.get("body") or {}).get("trace") or []):
                if isinstance(s, dict) and s.get("step") == "S5_cache":
                    return (s.get("status") == "ok"
                            and (s.get("data") or {}).get("hit") is True)
            return False

        def external_calls(reply):
            steps = (reply.get("body") or {}).get("trace") or []
            return [s.get("step") for s in steps
                    if isinstance(s, dict) and s.get("step") in
                    ("S5_external_search", "S5_search", "S6_external")]

        r1, r2 = replies[1], replies[2]
        results.append({
            "case_id": cid, "kind": kind, "formula": formula,
            "run1_wall_s": r1.get("wall_s"), "run2_wall_s": r2.get("wall_s"),
            "run1_source": (r1.get("body") or {}).get("source"),
            "run2_source": (r2.get("body") or {}).get("source"),
            "run2_cache_hit": cache_hit(r2),
            "run2_external_steps": external_calls(r2),
            "zero_external_calls_on_rerun": not external_calls(r2) and cache_hit(r2),
        })
    write_json(LOG_DIR / "modeE_summary.json", results)
    return results


def mode_F(api: API, recognition, resume):
    log.info("=== Mode F: recognition / classification ===")
    results = []
    for row in recognition:
        cid = row["case_id"]
        out = RUNS / "modeF_recognition" / f"{cid}.json"
        if resume and out.exists():
            log.info("F %s: skip (resume)", cid)
            continue
        payload = {"formula": row["input_text"]}
        reply = api.post("/api/parse-formula", payload, timeout=300)
        rec = {
            "case_id": cid,
            "input_text": row["input_text"],
            "expected_behaviour": row["expected_behaviour"],
            "request": payload,
            "http_status": reply.get("http_status"),
            "wall_s": reply.get("wall_s"),
            "response": reply.get("body"),
        }
        if cid == "R12":
            gen = api.post("/api/generate", {"formula": ""}, timeout=300)
            rec["generate_empty"] = {
                "http_status": gen.get("http_status"),
                "wall_s": gen.get("wall_s"),
                "response": gen.get("body"),
            }
        write_json(out, rec)
        results.append({"case_id": cid, "http_status": reply.get("http_status"),
                        "wall_s": reply.get("wall_s"),
                        "response_keys": sorted((reply.get("body") or {}).keys())})
        log.info("F %s %r: HTTP %s", cid, row["input_text"],
                 reply.get("http_status"))
    write_json(LOG_DIR / "modeF_summary.json", results)
    return results


def mode_G(api: API) -> None:
    import requests
    r = requests.get(f"{api.base_url}/openapi.json", timeout=120)
    paths = list((r.json() or {}).get("paths", {}))
    endpoint = "/api/calculations/predict-properties"
    out = RUNS / "modeG_handoff"
    if endpoint in paths:
        write_json(out / "status.json", {"status": "available", "paths": paths})
        log.info("G: endpoint exists (not run automatically; needs a CIF input "
                 "convention check) -> recorded as available but NOT RUN")
    else:
        write_json(out / "status.json", {
            "status": "NOT RUN",
            "reason": f"endpoint {endpoint} is not exposed by this server",
            "paths": paths,
        })
        log.info("G: NOT RUN - %s not in openapi paths", endpoint)


def mode_H() -> None:
    out = RUNS / "modeH_validation_gate"
    docs = ROOT / "docs" / "04_TESTING_AND_VALIDATION.md"
    write_json(out / "status.json", {
        "status": "NOT RUN",
        "reason": "requires 20 hand-picked defect CIFs from docs/04_TESTING_AND_"
                  "VALIDATION.md §4; that list is not available as files in this "
                  "repository, so the gate could not be exercised without "
                  "inventing inputs",
        "source_doc_exists": docs.exists(),
    })
    log.info("H: NOT RUN - no defect-CIF source list in the repo")


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", default="all",
                    help="A|B|C|C2|D|E|F|G|H|all (comma-separated allowed)")
    ap.add_argument("--cases", default="")
    ap.add_argument("--families", default="")
    ap.add_argument("--seeds", default="0,1,2")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--no-gpu", action="store_true",
                    help="assert CPU-only operation (no-op when the server is "
                         "already CPU; aborts if the server reports CUDA)")
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args(argv)

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(
                LOG_DIR / f"02_run_pipeline_{datetime.now():%Y%m%d_%H%M%S}.log",
                encoding="utf-8"),
        ],
    )

    modes = [m.strip().upper() for m in args.mode.split(",") if m.strip()]
    if "ALL" in modes:
        modes = ["A", "B", "C", "C2", "D", "E", "F", "G", "H"]
    cases = {c.strip() for c in args.cases.split(",") if c.strip()}
    families = {f.strip() for f in args.families.split(",") if f.strip()}
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]

    retry_log = RetryLog(LOG_DIR / "retries.jsonl")
    api = API(args.base_url, retry_log)

    try:
        health = api.health()
    except Exception as exc:                        # noqa: BLE001
        log.error("server unreachable at %s: %s", args.base_url, exc)
        return 3
    log.info("server health: %s", {k: health.get(k) for k in
                                   ("status", "mace_model", "mace_device",
                                    "has_mp_api_key", "crystallm_ready")})
    if args.no_gpu and str(health.get("mace_device", "")).lower() != "cpu":
        log.error("--no-gpu requested but the server reports device=%s",
                  health.get("mace_device"))
        return 3

    undoped, doped, recognition = load_case_tables()
    summary: Dict[str, Any] = {"modes": modes, "date":
                               datetime.now().isoformat(timespec="seconds")}
    t0 = time.perf_counter()
    try:
        if "A" in modes:
            summary["A"] = mode_A(api, undoped, cases, families, args.limit,
                                  args.resume, seeds)
        if "B" in modes:
            summary["B"] = mode_B(api, undoped, cases, families, args.limit,
                                  args.resume, seeds)
        if "C" in modes:
            summary["C"] = mode_C(api, doped, cases, args.resume)
        if "C2" in modes:
            summary["C2"] = mode_C2(api, doped, cases, args.resume, seeds)
        if "D" in modes:
            summary["D"] = mode_D(api, undoped, cases, families, args.limit,
                                  args.resume)
        if "E" in modes:
            summary["E"] = mode_E(api, undoped, doped, cases, args.limit,
                                  args.resume)
        if "F" in modes:
            summary["F"] = mode_F(api, recognition, args.resume)
        if "G" in modes:
            mode_G(api)
        if "H" in modes:
            mode_H()
    except RuntimeError as exc:
        log.error("infrastructure failure: %s", exc)
        summary["infrastructure_failure"] = str(exc)
        write_json(LOG_DIR / "02_run_summary.json", summary)
        return 3

    summary["total_wall_s"] = round(time.perf_counter() - t0, 1)

    # Keep earlier mode summaries: the brief's rerun order calls this script once
    # per mode, and a plain overwrite would leave only the last mode in the file.
    prev_path = LOG_DIR / "02_run_summary.json"
    try:
        prev = json.loads(prev_path.read_text(encoding="utf-8"))
    except Exception:                                # noqa: BLE001
        prev = None
    if isinstance(prev, dict) and prev.get("modes"):
        merged = dict(prev)
        merged["modes"] = sorted(set(prev.get("modes", [])) | set(modes))
        for mode in modes:
            if mode in summary:
                merged[mode] = summary[mode]
        merged["total_wall_s"] = round(
            float(prev.get("total_wall_s") or 0.0) + summary["total_wall_s"], 1)
        merged["date"] = summary["date"]
        summary = merged

    write_json(prev_path, summary)
    log.info("done in %.1f s", summary["total_wall_s"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
