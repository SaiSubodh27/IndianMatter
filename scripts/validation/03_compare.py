"""03_compare.py — compute PART F metrics with compare_lib and write per-case JSON.

Inputs
  01_pipeline_outputs/  (mode A/B/C/C2 runs from 02_run_pipeline.py)
  02_reference_mp/      (meta.json, reference_polymorphs.json, cif/)
  03_reference_cod/     (meta.json, cif/)

Output
  04_comparisons/{case_id}.json  (one per 52 CIF cases)

Undoped cases: outcome label per Mode B seed against the polymorph-aware
reference set (MP + COD), plus per-pair metrics pipeline<->MP, pipeline<->COD
and the MP<->COD baseline gap. Mode A (tier A control) is recorded too.

Doped cases: PART F.5 metrics — composition drift, lattice/volume error vs the
COD reference (VCA average vs experimental average), Vegard baseline from the
declared isostructural end members, ensemble spread over the K configs, route
A vs route B agreement, dopant site correctness (CrystalNN CN vs expected) and
the Mode C2 representation table.

Honesty rules: every failed computation is recorded as {"error": ...} or
{"status": "not_computable", "reason": ...} — nothing is invented. Structures
are compared with oxidation states stripped (some COD CIFs carry charges) and
with the brief's STRICT tolerances via compare_lib (used verbatim).

Usage:
  python scripts/validation/03_compare.py [--cases U01,D03] [--families F2]
      [--limit N] [--resume] [--log-level INFO]
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import re
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import compare_lib as CL                                     # noqa: E402

OUT = ROOT / "cif_validation"
RUNS = OUT / "01_pipeline_outputs"
LOG_DIR = OUT / "06_logs"
CMP = OUT / "04_comparisons"
CONFIG = OUT / "config"

LAT_EXACT = 1.0
LAT_GOOD = 3.0
DOPED_DRIFT_GATE = 3.0

log = logging.getLogger("compare")


# --------------------------------------------------------------------------
# structure helpers
# --------------------------------------------------------------------------
def strip_oxi(struct):
    try:
        s = struct.copy()
        if hasattr(s, "remove_oxidation_states"):
            s.remove_oxidation_states()
        else:                                        # older pymatgen API
            s.remove_oxidation_state_by_element(
                [el.symbol for el in s.composition.elements])
        return s
    except Exception:                                # noqa: BLE001
        return struct


def parse_cif_text(text: str):
    from io import StringIO
    from pymatgen.io.cif import CifParser
    for tol in (1.0, 2.0):
        try:
            parser = CifParser(StringIO(text), occupancy_tolerance=tol)
            structs = parser.parse_structures(primitive=False)
            if structs:
                return strip_oxi(structs[0])
        except Exception:                            # noqa: BLE001
            continue
    raise ValueError("unparseable CIF")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    import numpy as np

    def _default(o):
        if isinstance(o, np.bool_):
            return bool(o)
        if isinstance(o, np.integer):
            return int(o)
        if isinstance(o, np.floating):
            return float(o)
        if isinstance(o, (set, tuple)):
            return list(o)
        if hasattr(o, "as_dict"):
            return o.as_dict()
        return str(o)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False,
                               default=_default), encoding="utf-8")


def composition_fractions_from_struct(struct) -> Dict[str, float]:
    amounts = struct.composition.get_el_amt_dict()
    total = sum(amounts.values())
    return {el: amt / total for el, amt in amounts.items()} if total else {}


def composition_fractions_from_formula(formula: str) -> Dict[str, float]:
    """Fractions from a formula string; fractional stoichiometry such as
    LiNi1/3Mn1/3Co1/3O2 (which pymatgen cannot parse) is cleared first."""
    from fractions import Fraction
    from math import gcd

    from pymatgen.core import Composition

    text = formula
    if "/" in text:
        tokens = re.findall(r"([A-Z][a-z]?)(\d+/\d+|\d*\.?\d+)?", text)
        amounts: Dict[str, Fraction] = {}
        denoms = []
        for el, amt in tokens:
            if not el:
                continue
            frac = (Fraction(amt) if amt else Fraction(1)).limit_denominator(12)
            amounts[el] = amounts.get(el, Fraction(0)) + frac
            denoms.append(frac.denominator)
        lcm = 1
        for d in denoms:
            lcm = lcm * d // gcd(lcm, d)
        parts = []
        for el, a in amounts.items():
            n = int(round(float(a) * lcm))
            parts.append(el if n == 1 else f"{el}{n}")
        text = "".join(parts)
    amounts = Composition(text).get_el_amt_dict()
    total = sum(amounts.values())
    return {el: amt / total for el, amt in amounts.items()} if total else {}


# --------------------------------------------------------------------------
# references
# --------------------------------------------------------------------------
def load_reference_structures(case_id: str) -> Tuple[List[Dict], Dict]:
    """All polymorph members (MP + COD) for a case with target flags."""
    poly_file = OUT / "02_reference_mp" / case_id / "reference_polymorphs.json"
    if not poly_file.exists():
        return [], {}
    poly = read_json(poly_file)
    out: List[Dict[str, Any]] = []
    for group in poly.get("groups", []):
        for m in group.get("members", []):
            mid = m["id"]
            if m["source"] == "MP":
                path = OUT / "02_reference_mp" / case_id / "cif" / f"{mid}.cif"
            else:
                cid = mid.replace("COD-", "")
                path = (OUT / "03_reference_cod" / case_id / "cif"
                        / f"COD-{cid}.cif")
            if not path.exists():
                continue
            try:
                st = parse_cif_text(path.read_text(encoding="utf-8"))
            except Exception as exc:                 # noqa: BLE001
                log.warning("%s: reference %s unparseable: %s", case_id, mid, exc)
                continue
            out.append({"id": mid, "source": m["source"], "structure": st,
                        "is_target": bool(group.get("is_target")),
                        "group": group.get("label"),
                        "group_sg": group.get("sg_number")})
    return out, poly


def load_mp_meta(case_id: str) -> Tuple[Optional[Dict], Optional[Any]]:
    meta_file = OUT / "02_reference_mp" / case_id / "meta.json"
    if not meta_file.exists():
        return None, None
    meta = read_json(meta_file)
    prim = meta.get("primary")
    if not prim:
        return meta, None
    cif = OUT / "02_reference_mp" / case_id / "cif" / f"{prim['material_id']}.cif"
    if not cif.exists():
        return meta, None
    try:
        return meta, parse_cif_text(cif.read_text(encoding="utf-8"))
    except Exception:                                # noqa: BLE001
        return meta, None


def load_cod_meta(case_id: str, role_dir: Optional[Path] = None
                  ) -> Tuple[Optional[Dict], List[Dict]]:
    base = role_dir or (OUT / "03_reference_cod" / case_id)
    meta_file = base / "meta.json"
    if not meta_file.exists():
        return None, []
    meta = read_json(meta_file)
    entries = []
    for e in meta.get("entries", []):
        if not e.get("parse_ok") or not e.get("cif_file"):
            continue
        path = base / e["cif_file"]
        if not path.exists():
            continue
        try:
            st = parse_cif_text(path.read_text(encoding="utf-8"))
        except Exception:                            # noqa: BLE001
            continue
        entries.append({**e, "structure": st})
    return meta, entries


# --------------------------------------------------------------------------
# metric helpers
# --------------------------------------------------------------------------
def safe(fn, label: str) -> Any:
    try:
        return fn()
    except Exception as exc:                         # noqa: BLE001
        log.warning("metric %s failed: %s", label, exc)
        return {"error": f"{type(exc).__name__}: {exc}"[:300]}


def _stringify_keys(obj: Any) -> Any:
    """JSON-safe copy: compare_lib returns dicts keyed by Element/Species."""
    if isinstance(obj, dict):
        return {str(k): _stringify_keys(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_stringify_keys(v) for v in obj]
    return obj


def pair_metrics(gen, ref) -> Dict[str, Any]:
    """compare_lib.compare when compositions agree; documented fallback
    (volume/atom, density, space groups, XRD) when they do not."""
    out = safe(lambda: CL.compare(gen, ref), "compare")
    if isinstance(out, dict) and "error" not in out:
        out = _stringify_keys(out)
        out["mode"] = "full"
        return out
    fb: Dict[str, Any] = {"mode": "fallback_composition_differs"}
    i, j = gen.composition, ref.composition
    d = {el.symbol: round(100.0 * (i.get_atomic_fraction(el)
                                   - j.get_atomic_fraction(el)), 3)
         for el in set(i.elements) | set(j.elements)}
    fb["atomic_fraction_diff_pct_points"] = d
    fb["vol_per_atom_pct"] = safe(
        lambda: CL.pct(gen.volume / len(gen), ref.volume / len(ref)), "vol_pa")
    fb["density_pct"] = safe(lambda: CL.pct(gen.density, ref.density), "density")
    sg = safe(lambda: {"gen": CL.stable_sg(gen)[0], "ref": CL.stable_sg(ref)[0]},
              "sg")
    fb["sg"] = sg
    if isinstance(sg, dict) and sg.get("gen") is not None:
        fb["sg_match"] = sg["gen"] == sg.get("ref")
    fb["match_strict"] = safe(lambda: CL.match(gen, ref, CL.STRICT)[0], "strict")
    fb["match_loose"] = safe(lambda: CL.match(gen, ref, CL.LOOSE)[0], "loose")
    fb["xrd_cosine"] = safe(lambda: CL.xrd_similarity(gen, ref)["xrd_cosine"],
                            "xrd")
    return fb


def _conventional(struct):
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
    return SpacegroupAnalyzer(struct, symprec=0.01).get_conventional_standard_structure()


def lattice_report(gen, ref) -> Dict[str, Any]:
    """Lattice errors in the conventional setting (brief F.1: report lattice
    errors from the conventional cell, never from a primitive/supercell pair)."""
    for g, r, setting in ((safe(lambda: _conventional(gen), "conv_gen"),
                           safe(lambda: _conventional(ref), "conv_ref"),
                           "conventional (symprec=0.01)"),
                          (gen, ref, "as-written")):
        if not hasattr(g, "lattice") or not hasattr(r, "lattice"):
            continue
        le = safe(lambda: CL.lattice_errors(g, r), "lattice_errors")
        if isinstance(le, dict) and "error" not in le and le:
            return {**le, "lattice_setting": setting}
    return {"lattice_setting": "not_computable",
            "lattice_errors": "cells could not be mapped onto each other",
            "vol_per_atom_pct": safe(lambda: CL.pct(
                gen.volume / len(gen), ref.volume / len(ref)), "vol")}


def outcome_for(gen, refs: List[Dict]) -> Tuple[str, List[Dict]]:
    payload = [{"id": r["id"], "structure": r["structure"],
                "is_target": r["is_target"]} for r in refs]
    return safe(lambda: CL.classify_outcome(gen, payload, LAT_EXACT, LAT_GOOD),
                "outcome")


def primary_cod(entries: List[Dict]) -> Optional[Dict]:
    if not entries:
        return None
    with_r = [e for e in entries if e.get("Robs") is not None]
    if with_r:
        return min(with_r, key=lambda e: e["Robs"])
    return entries[0]


# --------------------------------------------------------------------------
# undoped comparison
# --------------------------------------------------------------------------
def compare_undoped(case: Dict[str, str]) -> Dict[str, Any]:
    cid = case["case_id"]
    refs, poly = load_reference_structures(cid)
    mp_meta, mp_primary = load_mp_meta(cid)
    cod_meta, cod_entries = load_cod_meta(cid)
    cod_prim = primary_cod(cod_entries)

    rec: Dict[str, Any] = {
        "case_id": cid, "kind": "undoped", "formula": case["formula"],
        "family": case["family"], "family_name": case["family_name"],
        "target_sg_hint": case["target_sg_hint"] or None,
        "polymorph_star": case["polymorph_star"] or None,
        "reference": {
            "mp_id": (mp_meta or {}).get("primary", {}).get("material_id"),
            "mp_selection_reason": (mp_meta or {}).get("primary", {}).get("selection_reason"),
            "mp_n_reference_set": (mp_meta or {}).get("n_reference_set"),
            "mp_status": (mp_meta or {}).get("status"),
            "cod_ids": [e["cod_id"] for e in cod_entries],
            "cod_primary_id": cod_prim["cod_id"] if cod_prim else None,
            "cod_status": (cod_meta or {}).get("status"),
            "polymorphs": (poly or {}).get("n_groups"),
            "target_group": (poly or {}).get("target_group"),
            "calc_type": (mp_meta or {}).get("primary", {}).get("calc_type"),
        },
        "modes": {},
    }

    # --- Mode A (tier A retrieval control) ---
    modeA = {}
    for tag in ("cold", "warm"):
        out = RUNS / "modeA_db_on" / case["family"] / cid / tag / "output.json"
        if not out.exists():
            continue
        body = read_json(out).get("body") or {}
        entry = {"source": body.get("source"),
                 "success": body.get("success"),
                 "wall_s": read_json(out).get("wall_s"),
                 "is_reliable": body.get("is_reliable")}
        cif = body.get("cif_string")
        if cif:
            entry["outcome_vs_reference_set"] = safe(
                lambda: outcome_for(parse_cif_text(cif), refs)[0], "outcome")
        else:
            # Brief E.1/E.2: an ambiguous answer is NOT auto-picked; every
            # candidate is evaluated and the case is scored as ambiguous.
            cands = body.get("candidate_matches") or []
            if cands or body.get("source") == "ambiguous_polymorphs":
                entry["ambiguous"] = True
                entry["asked"] = body.get("source") == "ambiguous_polymorphs"
                rows = []
                for c in cands:
                    text = c.get("cif_string")
                    st = parse_cif_text(text) if text else None
                    if st is None:
                        rows.append({"record_id": c.get("record_id"),
                                     "parse": "failed"})
                        continue
                    row: Dict[str, Any] = {
                        "record_id": c.get("record_id"),
                        "source": c.get("source"),
                        "space_group": c.get("space_group"),
                        "outcome": safe(lambda: outcome_for(st, refs)[0], "outcome"),
                    }
                    if mp_primary is not None:
                        row["vs_mp"] = lattice_report(st, mp_primary)
                    if cod_prim is not None:
                        row["vs_cod"] = lattice_report(st, cod_prim["structure"])
                    rows.append(row)
                entry["n_candidates"] = len(rows)
                entry["candidates"] = rows
                order = {"EXACT": 0, "GOOD": 1, "RIGHT-TOPOLOGY-WRONG-LATTICE": 2,
                         "WRONG-POLYMORPH": 3, "LOOSE-ONLY": 4, "FAIL": 5}
                best = min((r for r in rows if r.get("outcome")),
                           key=lambda r: order.get(r["outcome"], 9),
                           default=None)
                entry["best_outcome"] = (best or {}).get("outcome")
        modeA[tag] = entry
    rec["modes"]["A"] = modeA

    # --- Mode B (leave-out generation, 3 seeds) ---
    modeB = {}
    bdir = RUNS / "modeB_leaveout" / case["family"] / cid
    for seed in (0, 1, 2):
        out = bdir / f"seed{seed}" / "output.json"
        if not out.exists():
            continue
        reply = read_json(out)
        body = reply.get("body") or {}
        entry: Dict[str, Any] = {
            "source": body.get("source"), "success": body.get("success"),
            "wall_s": reply.get("wall_s"),
            "is_reliable": body.get("is_reliable"),
            "error_code": next((s.get("code") for s in reversed(
                body.get("trace") or []) if isinstance(s, dict) and s.get("code")),
                None),
            "n_candidates": len(body.get("candidate_matches") or []),
        }
        cif = body.get("cif_string")
        if not cif:
            entry["status"] = "no_cif"
            modeB[f"seed{seed}"] = entry
            continue
        gen = parse_cif_text(cif)
        entry["generated"] = {
            "reduced_formula": gen.composition.reduced_formula,
            "nsites": len(gen),
            "is_ordered": bool(gen.is_ordered),
            "lattice": {k: round(v, 5) for k, v in
                        zip(("a", "b", "c"), gen.lattice.abc)},
        }
        oc = safe(lambda: outcome_for(gen, refs), "outcome")
        if isinstance(oc, tuple) and len(oc) == 2:
            entry["outcome"] = oc[0]
            entry["outcome_rows"] = [
                {k: v for k, v in row.items() if k != "structure"}
                for row in oc[1]
            ] if isinstance(oc[1], list) else oc[1]
        else:
            entry["outcome"] = oc
        if mp_primary is not None:
            entry["vs_mp"] = {**pair_metrics(gen, mp_primary),
                              **lattice_report(gen, mp_primary)}
            entry["_ref_lattice_mp"] = {
                k: round(v, 5) for k, v in zip(("a", "b", "c"),
                                               mp_primary.lattice.abc)}
        if cod_prim is not None:
            entry["vs_cod"] = {**pair_metrics(gen, cod_prim["structure"]),
                               **lattice_report(gen, cod_prim["structure"])}
            entry["_ref_lattice_cod"] = {
                k: round(v, 5) for k, v in zip(("a", "b", "c"),
                                               cod_prim["structure"].lattice.abc)}
        modeB[f"seed{seed}"] = entry
    rec["modes"]["B"] = modeB

    # --- three-way baseline gap (MP primary vs COD primary) ---
    if mp_primary is not None and cod_prim is not None:
        rec["baseline_mp_vs_cod"] = {
            "mp_id": (mp_meta or {}).get("primary", {}).get("material_id"),
            "cod_id": cod_prim["cod_id"],
            **pair_metrics(mp_primary, cod_prim["structure"]),
            **lattice_report(mp_primary, cod_prim["structure"]),
        }
    else:
        rec["baseline_mp_vs_cod"] = {
            "status": "not_computable",
            "reason": "needs both an MP primary and a COD entry",
            "mp_available": mp_primary is not None,
            "cod_available": cod_prim is not None,
        }

    # --- aggregate outcome counts over the 3 seeds ---
    outs = [e.get("outcome") for e in modeB.values() if e.get("outcome")]
    rec["outcome_counts"] = {k: outs.count(k) for k in sorted(set(outs))}
    return rec


# --------------------------------------------------------------------------
# doped comparison
# --------------------------------------------------------------------------
def _cn_expected_number(cn_expected: str) -> Optional[int]:
    import re
    m = re.match(r"\s*(\d+)", cn_expected or "")
    return int(m.group(1)) if m else None


def site_correctness(struct, dopant: str, cn_expected: Optional[int]
                     ) -> Dict[str, Any]:
    """CN of the dopant sites (CrystalNN) and the fraction matching expected."""
    from pymatgen.analysis.local_env import CrystalNN
    idx = [i for i, s in enumerate(struct)
           if s.specie.symbol == dopant]
    if not idx:
        return {"status": "no_dopant_sites_found", "dopant": dopant}
    cnn = CrystalNN()
    cns = []
    for i in idx:
        try:
            cns.append(int(cnn.get_cn(struct, i)))
        except Exception:                            # noqa: BLE001
            cns.append(-1)
    out = {"dopant": dopant, "n_dopant_sites": len(idx), "cn_values": cns,
           "cn_median": sorted(cns)[len(cns) // 2]}
    if cn_expected is not None:
        n_ok = sum(1 for c in cns if c == cn_expected)
        out["cn_expected"] = cn_expected
        out["fraction_correct"] = round(n_ok / len(cns), 3)
    else:
        out["cn_expected"] = None
        out["fraction_correct"] = None
        out["note"] = "expected CN is not a number in the case table"
    return out


def composition_drift(gen_formula_fractions: Dict[str, float],
                      target_fractions: Dict[str, float]) -> Dict[str, Any]:
    rows = {}
    worst = 0.0
    for el in sorted(set(target_fractions) | set(gen_formula_fractions)):
        t = target_fractions.get(el, 0.0)
        g = gen_formula_fractions.get(el, 0.0)
        if t <= 0:
            d = None if g == 0 else 100.0
        else:
            d = 100.0 * abs(g - t) / t
            worst = max(worst, d)
        rows[el] = {"target": round(t, 5), "gen": round(g, 5),
                    "pct": None if d is None else round(d, 3)}
    return {"per_element": rows,
            "worst_pct": round(worst, 3),
            "gate_pct": DOPED_DRIFT_GATE,
            "passes_gate": worst <= DOPED_DRIFT_GATE}


def vegard_baseline(case: Dict[str, str], cod_struct) -> Dict[str, Any]:
    """Volume-per-atom Vegard prediction from declared MP end members."""
    ends = [x.strip() for x in case.get("vegard_end_members", "").split("|")
            if x.strip()]
    weights_raw = [x.strip() for x in case.get("vegard_weights", "").split("|")
                   if x.strip()]
    if len(ends) < 2 or len(weights_raw) != len(ends):
        return {"status": "not_applicable",
                "reason": case.get("vegard_note") or "no isostructural end members"}
    weights = [float(w) for w in weights_raw]
    total = sum(weights)
    weights = [w / total for w in weights]
    vpa = []
    used = []
    for end, w in zip(ends, weights):
        meta_file = (OUT / "02_reference_mp" / case["case_id"] / "vegard"
                     / _slug(end) / "meta.json")
        if not meta_file.exists():
            return {"status": "not_computable",
                    "reason": f"end member {end} has no MP meta"}
        meta = read_json(meta_file)
        prim = meta.get("primary")
        if not prim:
            return {"status": "not_computable",
                    "reason": f"end member {end} has no MP entry <= 0.10 eV/atom"}
        cif = (OUT / "02_reference_mp" / case["case_id"] / "vegard"
               / _slug(end) / "cif" / f"{prim['material_id']}.cif")
        st = parse_cif_text(cif.read_text(encoding="utf-8"))
        vpa.append(st.volume / len(st))
        used.append({"formula": end, "mp_id": prim["material_id"],
                     "weight": round(w, 4),
                     "vol_per_atom": round(st.volume / len(st), 5)})
    pred = sum(w * v for w, v in zip(weights, vpa))
    out = {"status": "ok", "end_members": used,
           "predicted_vol_per_atom": round(pred, 5),
           "note": "Vegard interpolation of volume per atom between the "
                   "declared isostructural MP end members"}
    if cod_struct is not None:
        cod_vpa = cod_struct.volume / len(cod_struct)
        out["cod_vol_per_atom"] = round(cod_vpa, 5)
        out["vegard_error_pct"] = round(CL.pct(pred, cod_vpa), 3)
        out["equivalent_length_pred_A"] = round(pred ** (1 / 3), 5)
        out["equivalent_length_cod_A"] = round(cod_vpa ** (1 / 3), 5)
    else:
        out["cod_vol_per_atom"] = None
        out["vegard_error_pct"] = None
    return out


def _slug(text: str) -> str:
    import re
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip())


def compare_doped(case: Dict[str, str]) -> Dict[str, Any]:
    cid = case["case_id"]
    request_formula = case["request_formula"]
    target_fracs = composition_fractions_from_formula(request_formula)
    mp_meta, mp_primary = load_mp_meta(cid)
    cod_meta, cod_entries = load_cod_meta(cid)
    cod_prim = primary_cod(cod_entries)
    if cod_prim is None:
        parent_cod_meta, parent_entries = load_cod_meta(
            cid, OUT / "03_reference_cod" / cid / "parent")
        cod_prim = primary_cod(parent_entries)
        parent_ref_note = ("no experimental entry for the doped composition; "
                           "comparisons below use the PARENT reference and are "
                           "flagged") if cod_prim else None
    else:
        parent_ref_note = None

    rec: Dict[str, Any] = {
        "case_id": cid, "kind": "doped", "family": "D",
        "request_formula": request_formula,
        "parent": case.get("parent"),
        "parent_formula": case.get("parent_formula"),
        "dopant_expected": case.get("dopant_replaced_expected"),
        "cn_expected": case.get("cn_expected"),
        "compensation_expected": case.get("compensation"),
        "special_test": case.get("special_test"),
        "reference": {
            "mp_status": (mp_meta or {}).get("status"),
            "cod_status": (cod_meta or {}).get("status"),
            "cod_ids": [e["cod_id"] for e in cod_entries],
            "cod_primary_id": cod_prim["cod_id"] if cod_prim else None,
            "parent_reference_used": parent_ref_note is not None,
            "note": parent_ref_note,
        },
    }

    from pymatgen.core import Composition
    dopant = case.get("dopant_replaced_expected", "").split("->")[0]
    dopant = "".join(ch for ch in dopant if ch.isalpha()) or None
    if dopant and len(dopant) > 2:
        dopant = dopant[:2]
    cn_exp = _cn_expected_number(case.get("cn_expected", ""))

    # ---------------- route A (generate) ----------------
    routeA_dir = RUNS / "modeC_doped" / cid / "route_generate"
    routeB_dir = RUNS / "modeC_doped" / cid / "route_dopedcif"
    routes: Dict[str, Any] = {}
    defs = {"route_generate": routeA_dir, "route_dopedcif": routeB_dir}
    for name, d in defs.items():
        out = d / "output.json"
        if not out.exists():
            routes[name] = {"status": "not_run"}
            continue
        reply = read_json(out)
        body = reply.get("body") or {}
        info: Dict[str, Any] = {
            "source": body.get("source"),
            "status": body.get("status"),
            "success": body.get("success"),
            "wall_s": reply.get("wall_s"),
            "representation": body.get("representation"),
            "notes": str(body.get("notes"))[:400],
        }
        cifs = []
        if name == "route_generate":
            for c in body.get("enumerated_configs") or []:
                cifs.append({"cif": c.get("cif_string"),
                             "rank": c.get("rank"),
                             "ewald_energy": c.get("ewald_energy")})
            vca = body.get("vca_cif_string")
            home = routeA_dir
        else:
            for cif in body.get("cifs") or []:
                cifs.append({"cif": cif})
            vca = None
            ordered = [c for c in (body.get("cifs") or [])]
            home = routeB_dir
            if body.get("status") != "ok" or not ordered:
                # needs_input / unsupported: keep the answer, compare nothing
                routes[name] = info
                continue
            vca = ordered[0] if len(ordered) == 1 else None
        configs = []
        for i, c in enumerate(cifs):
            if not c.get("cif"):
                continue
            try:
                st = parse_cif_text(c["cif"])
            except Exception as exc:                 # noqa: BLE001
                configs.append({"rank": i + 1, "error": str(exc)[:200]})
                continue
            cfg = {
                "rank": c.get("rank") or i + 1,
                "ewald_energy": c.get("ewald_energy"),
                "reduced_formula": st.composition.reduced_formula,
                "nsites": len(st),
                "is_ordered": bool(st.is_ordered),
                "vol_per_atom": round(st.volume / len(st), 5),
                "composition_drift": composition_drift(
                    composition_fractions_from_struct(st), target_fracs),
            }
            if dopant:
                cfg["site_correctness"] = safe(
                    lambda: site_correctness(st, dopant, cn_exp), "site")
            if cod_prim is not None:
                cfg["vs_cod"] = {**pair_metrics(st, cod_prim["structure"]),
                                 **lattice_report(st, cod_prim["structure"])}
            configs.append(cfg)
        info["n_configs"] = len(configs)
        info["configs"] = configs
        if vca:
            try:
                vst = parse_cif_text(vca)
                info["vca"] = {
                    "reduced_formula": vst.composition.reduced_formula,
                    "nsites": len(vst),
                    "is_ordered": bool(vst.is_ordered),
                    "vol_per_atom": round(vst.volume / len(vst), 5),
                    "composition_drift": composition_drift(
                        composition_fractions_from_struct(vst), target_fracs),
                }
                if cod_prim is not None:
                    info["vca"]["vs_cod"] = {
                        **pair_metrics(vst, cod_prim["structure"]),
                        **lattice_report(vst, cod_prim["structure"])}
                if dopant:
                    info["vca"]["site_correctness"] = safe(
                        lambda: site_correctness(vst, dopant, cn_exp), "site")
            except Exception as exc:                 # noqa: BLE001
                info["vca"] = {"error": str(exc)[:200]}
        # ensemble spread over ordered configs
        vpas = [c["vol_per_atom"] for c in configs
                if isinstance(c, dict) and c.get("vol_per_atom")]
        if len(vpas) >= 2:
            import statistics
            info["ensemble_spread"] = {
                "n_configs": len(vpas),
                "vol_per_atom_mean": round(statistics.mean(vpas), 5),
                "vol_per_atom_std": round(statistics.stdev(vpas), 5),
                "mace_energy": "not available (sweep configs returned unrelaxed)",
            }
        routes[name] = info

    rec["routes"] = routes

    # ---------------- route agreement ----------------
    ra = (routes.get("route_generate") or {}).get("configs") or []
    rb = (routes.get("route_dopedcif") or {}).get("configs") or []
    if ra and rb and "error" not in ra[0] and "error" not in rb[0]:
        try:
            ga = parse_cif_text((routeA_dir / "cfg0.cif").read_text())
            gb = parse_cif_text((routeB_dir / "cfg0.cif").read_text())
            rec["route_agreement"] = {
                "composition_equal": (ga.composition.reduced_formula
                                      == gb.composition.reduced_formula),
                "strict_match": safe(lambda: CL.match(ga, gb, CL.STRICT)[0], "route"),
                "vol_per_atom_pct_diff": round(CL.pct(ga.volume / len(ga),
                                                      gb.volume / len(gb)), 3),
                "note": "route A = generate doped branch, route B = doped-cif; "
                        "different engines, so a mismatch is a finding",
            }
        except Exception as exc:                     # noqa: BLE001
            rec["route_agreement"] = {"error": str(exc)[:300]}
    else:
        rec["route_agreement"] = {
            "status": "not_computable",
            "reason": "one or both routes produced no ordered config",
        }

    # ---------------- Vegard baseline ----------------
    rec["vegard"] = safe(
        lambda: vegard_baseline(case, cod_prim["structure"] if cod_prim else None),
        "vegard")

    # ---------------- mode C2 representation table ----------------
    c2: Dict[str, Any] = {}
    for rep in ("vca", "enumeration", "sqs", "ewald_mc"):
        for route in ("A", "B"):
            d = RUNS / "modeC2_representations" / cid / rep / f"route{route}"
            out = d / "output.json"
            if not out.exists():
                continue
            reply = read_json(out)
            body = reply.get("body") or {}
            entry: Dict[str, Any] = {
                "route": route,
                "source": body.get("source"), "status": body.get("status"),
                "success": body.get("success"),
                "wall_s": reply.get("wall_s"),
                "relaxation_skipped": body.get("relaxation_skipped"),
                "notes": str(body.get("notes"))[:300],
                "error_code": next((s.get("code") for s in reversed(
                    body.get("trace") or []) if isinstance(s, dict) and s.get("code")),
                    None),
            }
            texts = [c.get("cif_string") for c in
                     (body.get("enumerated_configs") or []) if c.get("cif_string")]
            if not texts:
                texts = list(body.get("cifs") or [])
            entry["n_configs"] = len(texts)
            if texts:
                try:
                    best = parse_cif_text(texts[0])
                    entry["best"] = {
                        "is_ordered": bool(best.is_ordered),
                        "reduced_formula": best.composition.reduced_formula,
                        "nsites": len(best),
                        "vol_per_atom": round(best.volume / len(best), 5),
                        "composition_drift": composition_drift(
                            composition_fractions_from_struct(best), target_fracs),
                    }
                    if cod_prim is not None:
                        entry["best"]["vs_cod"] = {
                            **pair_metrics(best, cod_prim["structure"]),
                            **lattice_report(best, cod_prim["structure"])}
                except Exception as exc:             # noqa: BLE001
                    entry["best"] = {"error": str(exc)[:200]}
            vca = body.get("vca_cif_string")
            if vca:
                try:
                    vst = parse_cif_text(vca)
                    entry["vca"] = {
                        "is_ordered": bool(vst.is_ordered),
                        "vol_per_atom": round(vst.volume / len(vst), 5),
                        "composition_drift": composition_drift(
                            composition_fractions_from_struct(vst), target_fracs),
                    }
                    if cod_prim is not None:
                        entry["vca"]["vs_cod"] = {
                            **pair_metrics(vst, cod_prim["structure"]),
                            **lattice_report(vst, cod_prim["structure"])}
                except Exception as exc:             # noqa: BLE001
                    entry["vca"] = {"error": str(exc)[:200]}
            c2[f"{rep}/route{route}"] = entry
    if c2:
        rec["modeC2"] = c2
    return rec


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", default="")
    ap.add_argument("--all", action="store_true",
                    help="compare every case (the default; accepted for the "
                         "brief's command form)")
    ap.add_argument("--families", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args(argv)

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(
                      LOG_DIR / f"03_compare_{datetime.now():%Y%m%d_%H%M%S}.log",
                      encoding="utf-8")])

    with (CONFIG / "cases_undoped_40.csv").open(encoding="utf-8") as fh:
        undoped = list(csv.DictReader(fh))
    with (CONFIG / "cases_doped_12.csv").open(encoding="utf-8") as fh:
        doped = list(csv.DictReader(fh))

    cases = {c.strip() for c in args.cases.split(",") if c.strip()}
    families = {f.strip() for f in args.families.split(",") if f.strip()}

    plan = [("undoped", r) for r in undoped
            if (not cases or r["case_id"] in cases)
            and (not families or r["family"] in families)]
    plan += [("doped", r) for r in doped
             if (not cases or r["case_id"] in cases)
             and (not families or "D" in families)]
    if args.limit:
        plan = plan[:args.limit]

    ok, failed = 0, 0
    for kind, case in plan:
        cid = case["case_id"]
        out = CMP / f"{cid}.json"
        if args.resume and out.exists():
            log.info("%s: skip (resume)", cid)
            ok += 1
            continue
        try:
            rec = (compare_undoped(case) if kind == "undoped"
                   else compare_doped(case))
            rec["computed_at"] = datetime.now().isoformat(timespec="seconds")
            write_json(out, rec)
            ok += 1
            log.info("%s: written", cid)
        except Exception as exc:                     # noqa: BLE001
            failed += 1
            log.error("%s: comparison failed: %s", cid, exc)
            log.debug(traceback.format_exc())
            write_json(CMP / f"{cid}.json", {
                "case_id": cid, "status": "comparison_error",
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc()[-2000:],
            })
    log.info("done: %d written, %d errors", ok, failed)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
