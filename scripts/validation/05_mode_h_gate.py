"""Mode H - seeded-defect tests for the validation gate (brief PART E / docs 4).

Takes good reference CIFs, injects the defect classes listed in
docs/docset/04_TESTING_AND_VALIDATION.md section 4, and runs the pipeline's own
gate (`cif_pipeline.validate.validate_structure`) on each corrupted structure.

Writes:
  cif_validation/01_pipeline_outputs/modeH_validation_gate/results.json
  cif_validation/01_pipeline_outputs/modeH_validation_gate/status.json
  cif_validation/06_logs/modeH_summary.json
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "cif_validation"
RUNS = OUT / "01_pipeline_outputs"
LOG_DIR = OUT / "06_logs"
RUN_DIR = RUNS / "modeH_validation_gate"

sys.path.insert(0, str(ROOT / "cif_generator"))

from pymatgen.core import Structure                      # noqa: E402
from pymatgen.io.cif import CifWriter                    # noqa: E402

from cif_pipeline.validate import validate_structure     # noqa: E402

log = logging.getLogger("modeH")
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s modeH: %(message)s")


def load_cases() -> list[dict]:
    path = OUT / "config" / "cases_undoped_40.csv"
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def pick_good_cifs(n: int) -> list[dict]:
    """Smallest ordered reference CIF per case, at most `n` cases."""
    picks: list[dict] = []
    for row in sorted(load_cases(), key=lambda r: r["case_id"]):
        cid = row["case_id"]
        cdir = OUT / "02_reference_mp" / cid / "cif"
        if not cdir.exists():
            continue
        best = None
        for f in sorted(cdir.glob("*.cif")):
            try:
                s = Structure.from_file(str(f))
            except Exception:                        # noqa: BLE001
                continue
            if not s.is_ordered or not (2 <= len(s) <= 80):
                continue
            key = (len(s), f.stat().st_size)
            if best is None or key < best[0]:
                best = (key, f, s)
        if best is None:
            continue
        picks.append({"case_id": cid, "family": row.get("family", ""),
                      "formula": row.get("formula", ""),
                      "cif_path": str(best[1]), "structure": best[2]})
        if len(picks) >= n:
            break
    return picks


def _cif_text(s: Structure) -> str:
    return str(CifWriter(s, symprec=0.01))


def _atom_site_loop(lines: list[str]):
    """Return (column_tags, index_of_first_data_line) for the atom-site loop."""
    start = None
    for k, ln in enumerate(lines):
        if ln.strip() == "loop_":
            start = k
        if start is not None and ln.strip().startswith("_atom_site_"):
            cols = []
            j = k
            while j < len(lines) and lines[j].strip().startswith("_"):
                cols.append(lines[j].strip())
                j += 1
            return cols, j
    return [], None


def _inject_nan(cif_text: str) -> str:
    lines = cif_text.splitlines()
    cols, start = _atom_site_loop(lines)
    if not cols or start is None:
        return cif_text
    try:
        xcol = cols.index("_atom_site_fract_x")
    except ValueError:
        return cif_text
    for k in range(start, len(lines)):
        parts = lines[k].split()
        if len(parts) >= len(cols) and not parts[0].startswith("_"):
            parts[xcol] = "nan"
            lines[k] = " ".join(parts)
            break
    return "\n".join(lines)


def _inject_wrong_sg_header(cif_text: str) -> str:
    out = []
    for ln in cif_text.splitlines():
        if ln.strip().startswith("_symmetry_space_group_name_H-M"):
            out.append("_symmetry_space_group_name_H-M   'P 1'")
        else:
            out.append(ln)
    return "\n".join(out)


DEFECTS = ["overlap", "occupancy", "composition_removed", "charge_swap",
           "tiny_cell", "huge_cell", "wrong_sg_header", "nan_coordinate"]

# Which check the gate is *supposed* to fail on for each defect. None means the
# gate has no corresponding check (a header change alone leaves a valid
# structure). For volume defects the gate deliberately only warns.
EXPECTED_CHECK = {
    "overlap": "min_interatomic_distance",
    "occupancy": "occupancy_sum",
    "composition_removed": "composition_drift",
    "charge_swap": "composition_drift",
    "tiny_cell": "volume_per_atom",
    "huge_cell": "volume_per_atom",
    "wrong_sg_header": None,
    "nan_coordinate": "parse",
}


def make_defect(kind: str, s: Structure, formula: str):
    """Return (structure_for_gate, note). structure None => parse-level defect."""
    if kind == "overlap":
        if len(s) < 2:
            return None, "structure has fewer than 2 sites"
        s2 = s.copy()
        target = s2[0].coords
        s2.translate_sites([1], target + [0.2, 0.0, 0.0] - s2[1].coords,
                           frac_coords=False)
        return s2, "site 1 moved to 0.2 A from site 0"

    if kind == "occupancy":
        # pymatgen refuses to build a Site with occupancy > 1, so inject the
        # bad occupancy through the CIF text and let the parser/gate see it.
        lines = _cif_text(s).splitlines()
        try:
            i = next(k for k, ln in enumerate(lines)
                     if ln.strip().startswith("_atom_site_occupancy"))
        except StopIteration:
            return None, "CIF writer did not emit an occupancy column"
        for k in range(i + 1, len(lines)):
            parts = lines[k].split()
            if len(parts) >= 4 and not parts[0].startswith("_"):
                parts[-1] = "1.3"
                lines[k] = " ".join(parts)
                break
        text = "\n".join(lines)
        try:
            return Structure.from_str(text, fmt="cif"), \
                "one site occupancy set to 1.3 in the CIF"
        except Exception as exc:                   # noqa: BLE001
            return None, f"parse rejected occupancy 1.3: {exc}"

    if kind == "composition_removed":
        s2 = s.copy()
        removed = s2[0].species.elements[0].symbol
        s2.remove_sites([0])
        return s2, f"one {removed} site deleted"

    if kind == "charge_swap":
        s2 = s.copy()
        old = s2[0].species.elements[0].symbol
        new = "Na" if old != "Na" else "Ca"
        s2.replace(0, new)
        return s2, f"site 0: {old} replaced by {new} (different valence)"

    if kind == "tiny_cell":
        s2 = s.copy()
        s2.scale_lattice(s2.volume * 0.027)        # linear x0.3
        return s2, "lattice scaled to 0.3x linear"

    if kind == "huge_cell":
        s2 = s.copy()
        s2.scale_lattice(s2.volume * 27.0)         # linear x3
        return s2, "lattice scaled to 3x linear"

    if kind == "wrong_sg_header":
        text = _inject_wrong_sg_header(_cif_text(s))
        try:
            return Structure.from_str(text, fmt="cif"), \
                "SG header set to P 1 (coordinates unchanged)"
        except Exception as exc:                   # noqa: BLE001
            return None, f"parse rejected the edited header: {exc}"

    if kind == "nan_coordinate":
        text = _inject_nan(_cif_text(s))
        try:
            return Structure.from_str(text, fmt="cif"), "nan written to a coordinate"
        except Exception as exc:                   # noqa: BLE001
            return None, f"parse rejected nan coordinate: {type(exc).__name__}"

    raise KeyError(kind)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Mode H seeded-defect gate test")
    ap.add_argument("--n", type=int, default=20, help="number of good CIFs")
    args = ap.parse_args(argv)

    RUN_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    picks = pick_good_cifs(args.n)
    log.info("selected %d good reference CIFs", len(picks))
    if not picks:
        print("no good CIFs found - run 01_fetch_references.py first")
        return 2

    rows = []
    per_defect = {d: {"n": 0, "detected": 0, "not_detected": 0,
                      "overall_rejected": 0, "parse_rejected": 0,
                      "not_applicable": 0}
                  for d in DEFECTS}
    baseline_fail_counts: dict[str, int] = {}
    good_rejected = 0
    t0 = time.perf_counter()

    for pick in picks:
        s = pick["structure"]
        formula = pick["formula"] or s.composition.reduced_formula

        # baseline: the clean CIF should pass the gate (false-reject control)
        base = validate_structure(s, target_composition=formula)
        base_fails = [i.check for i in base.items if i.status == "fail"]
        for chk in base_fails:
            baseline_fail_counts[chk] = baseline_fail_counts.get(chk, 0) + 1
        if not base.passed:
            good_rejected += 1
        log.info("%s baseline passed=%s fails=%s", pick["case_id"],
                 base.passed, base_fails)

        for kind in DEFECTS:
            entry = {"case_id": pick["case_id"], "defect": kind,
                     "expected_check": EXPECTED_CHECK[kind]}
            try:
                bad, note = make_defect(kind, s, formula)
            except Exception as exc:               # noqa: BLE001
                bad, note = None, f"injection error: {exc}"
            entry["note"] = note

            if bad is None:
                per_defect[kind]["n"] += 1
                if "parse rejected" in note:
                    per_defect[kind]["parse_rejected"] += 1
                    # a parse rejection is also a rejection by the pipeline
                    per_defect[kind]["detected"] += 1
                    entry["outcome"] = "rejected_at_parse"
                    entry["detected"] = True
                else:
                    per_defect[kind]["not_applicable"] += 1
                    entry["outcome"] = "not_applicable"
                    entry["detected"] = None
                rows.append(entry)
                continue

            try:
                rep = validate_structure(bad, target_composition=formula)
                failed = [i.check for i in rep.items if i.status == "fail"]
                warned = [i.check for i in rep.items if i.status == "warn"]
                expected = EXPECTED_CHECK[kind]
                if expected is None:
                    detected = False          # gate has no such check
                elif expected == "volume_per_atom":
                    detected = False          # warn-only by design
                else:
                    detected = expected in failed
                entry["gate_passed"] = bool(rep.passed)
                entry["failed_checks"] = failed
                entry["warn_checks"] = warned
                entry["detected"] = detected
                entry["outcome"] = ("accepted" if rep.passed
                                    else "rejected")
            except Exception as exc:               # noqa: BLE001
                entry["gate_passed"] = False
                entry["detected"] = True           # gate errored => not exported
                entry["outcome"] = "gate_error"
                entry["note"] = f"{note}; gate raised {type(exc).__name__}: {exc}"

            per_defect[kind]["n"] += 1
            if entry["detected"]:
                per_defect[kind]["detected"] += 1
            else:
                per_defect[kind]["not_detected"] += 1
            if entry["outcome"] != "accepted":
                per_defect[kind]["overall_rejected"] += 1
            rows.append(entry)

    testable = sum(v["n"] - v["not_applicable"]
                   for v in per_defect.values())
    detected = sum(v["detected"] for v in per_defect.values())
    not_detected = sum(v["not_detected"] for v in per_defect.values())
    overall_rejected = sum(v["overall_rejected"] for v in per_defect.values())
    parse_rejected = sum(v["parse_rejected"] for v in per_defect.values())
    total_corrupted = sum(v["n"] for v in per_defect.values())
    fa = not_detected / testable if testable else None
    fr = good_rejected / len(picks)

    wall = round(time.perf_counter() - t0, 1)
    summary = {
        "status": "RUN",
        "date": datetime.now().isoformat(timespec="seconds"),
        "n_good_cifs": len(picks),
        "n_corrupted_total": total_corrupted,
        "n_corrupted_testable": testable,
        "detected_on_expected_check": detected,
        "not_detected": not_detected,
        "overall_rejected": overall_rejected,
        "parse_rejected": parse_rejected,
        "defect_detection_rate": round(detected / testable, 4) if testable else None,
        "false_accept_rate": round(fa, 4) if fa is not None else None,
        "false_reject_rate": round(fr, 4),
        "good_cifs_rejected": good_rejected,
        "baseline_fail_counts": baseline_fail_counts,
        "per_defect": per_defect,
        "wall_s": wall,
        "gate": "cif_pipeline.validate.validate_structure (same function the "
                "pipeline export gate uses)",
        "note": "20 good reference CIFs x 8 defect classes. 'Detected' means "
                "the injected defect tripped the check it targets (or was "
                "rejected at parse); warnings do not block export, so cell-"
                "volume defects and header edits are not detected. Overall "
                "gate rejection is also reported because the clean baselines "
                "already fail the CIF roundtrip check.",
    }
    (RUN_DIR / "status.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8")
    (RUN_DIR / "results.json").write_text(
        json.dumps({"summary": summary, "rows": rows}, indent=2),
        encoding="utf-8")
    (LOG_DIR / "modeH_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8")

    log.info("defect detection %s (%d/%d), false reject %s, %.1fs",
             summary["defect_detection_rate"], detected, testable,
             summary["false_reject_rate"], wall)
    print(json.dumps({k: summary[k] for k in
                      ("n_good_cifs", "n_corrupted_total",
                       "n_corrupted_testable", "detected_on_expected_check",
                       "not_detected", "overall_rejected", "parse_rejected",
                       "defect_detection_rate", "false_accept_rate",
                       "false_reject_rate", "wall_s")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
