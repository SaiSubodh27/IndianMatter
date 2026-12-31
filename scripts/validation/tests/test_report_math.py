"""test_report_math.py — synthetic tests for the report aggregation helpers.

The report's numbers must be reproducible from 04_comparisons; these tests pin
the arithmetic (median, p90, MAPE-of-abc, outcome counting, baseline gap) with
hand-computed fixtures.

Run:  python scripts/validation/tests/test_report_math.py
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "04_make_report.py"


def load_module():
    spec = importlib.util.spec_from_file_location("report_mod", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


M = load_module()
failures = []


def check(name, got, want, tol=1e-9):
    ok = (abs(got - want) <= tol) if isinstance(got, (int, float)) and \
        isinstance(want, (int, float)) else got == want
    print(f"{'PASS' if ok else 'FAIL'}  {name}: got={got!r} want={want!r}")
    if not ok:
        failures.append(name)


# --- basic aggregates -------------------------------------------------------
check("median odd", M.median([1.0, 5.0, 3.0]), 3.0)
check("median even", M.median([1.0, 2.0, 3.0, 4.0]), 2.5)
check("median empty", M.median([]), None)
check("mean", M.mean([1.0, 2.0, 6.0]), 3.0)
check("p90 of 1..10", M.p90([float(i) for i in range(1, 11)]), 9.1, 1e-6)

# --- lattice percentage math ------------------------------------------------
# a: +2 %, b: -4 %, c: +0 %  -> mean of abs = 2.0, max abs = 4.0
entry = {"a_pct": 2.0, "b_pct": -4.0, "c_pct": 0.0}
check("lattice_pcts", M.lattice_pcts(entry), [2.0, -4.0, 0.0])
check("mean_abs", M.mean_abs(M.lattice_pcts(entry)), 2.0)
check("max_abs", M.max_abs(M.lattice_pcts(entry)), 4.0)
check("missing axis ignored", M.mean_abs(M.lattice_pcts({"a_pct": 3.0})), 3.0)
check("no axes", M.mean_abs([]), None)
check("pct guard", M.pct(1.0, 0.0), None)

# --- outcome counting over an undoped case ----------------------------------
cases = [dict(case_id="X01", family="F1", family_name="fam",
              formula="NaCl", target_sg_hint="225", polymorph_star="")]
comps = {"X01": {
    "case_id": "X01", "family": "F1",
    "modes": {"B": {
        "seed0": {"outcome": "EXACT",
                  "vs_mp": {"a_pct": 0.5, "b_pct": -0.5, "c_pct": 0.0,
                            "sg_match": True, "match_strict": True},
                  "vs_cod": {"a_pct": 2.0, "b_pct": 2.0, "c_pct": 2.0,
                             "match_strict": True}},
        "seed1": {"outcome": "WRONG-POLYMORPH",
                  "vs_mp": {"a_pct": 4.0, "b_pct": 4.0, "c_pct": 4.0,
                            "sg_match": False, "match_strict": False}},
        "seed2": {"status": "no_cif"},
    }},
    "reference": {"mp_id": "mp-1", "cod_ids": ["111"], "polymorphs": 2},
    "baseline_mp_vs_cod": {"a_pct": -1.0, "b_pct": -1.0, "c_pct": -1.0},
}}
rows = M.undoped_rows(comps, cases)
r = rows[0]
check("seed0 outcome", r["seed0"], "EXACT")
check("seed1 outcome", r["seed1"], "WRONG-POLYMORPH")
check("seed2 NO-OUTPUT", r["seed2"], "NO-OUTPUT")
# MAPE_mp per seed: seed0 mean(|0.5,-0.5,0|)=0.3333, seed1 mean(|4,4,4|)=4.0
# -> mean over the two recorded seeds = 2.167
check("mape_mp", r["mape_mp"], 2.167, 1e-3)
check("baseline max abs", r["baseline_max_abs_pct"], 1.0)
check("sg match rate", r["sg_match_rate_mp"], 0.5)

fam = M.family_table(rows, "mp")
check("family rows", len(fam), 1)
check("family runs (incl. NO-OUTPUT label)", fam[0]["n_runs"], 3)
check("family EXACT", fam[0]["EXACT"], 1)
check("family FAIL includes NO-OUTPUT", fam[0]["FAIL"], 1)
check("family n_cases", fam[0]["n_cases"], 1)

# --- recognition statuses ---------------------------------------------------
rec_cases = [dict(case_id="R01", input_text="LLZO",
                  expected_behaviour="resolve to Li7La3Zr2O12")]
def test_report_math():
    assert not failures, failures


if __name__ == "__main__":
    print("\n%d failure(s)" % len(failures))
    sys.exit(1 if failures else 0)
