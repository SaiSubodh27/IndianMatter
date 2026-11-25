"""Synthetic tests for compare_lib (PART G of the validation brief).

Expected values are the ones the brief marks [TESTED]. Run:
    pytest scripts/validation/tests/test_compare_lib.py -q
"""
import warnings

import numpy as np
import pytest

warnings.filterwarnings("ignore")

from pymatgen.core import Lattice, Structure

from compare_lib import (
    classify_outcome,
    compare,
    sg_sweep,
    stable_sg,
)


def rocksalt(a):
    return Structure.from_spacegroup(
        "Fm-3m", Lattice.cubic(a), ["Mg", "O"], [[0, 0, 0], [0.5, 0.5, 0.5]]
    )


@pytest.fixture(scope="module")
def ref():
    return rocksalt(4.21)


def test_1_identical_zero_error(ref):
    r = compare(ref.copy(), ref)
    assert r["composition_match"] is True
    assert r["sg_match"] is True
    assert bool(r["match_strict"]) is True
    assert float(r["rms_strict"]) == pytest.approx(0.0, abs=1e-6)
    assert float(r["a_pct"]) == pytest.approx(0.0, abs=1e-6)
    assert float(r["b_pct"]) == pytest.approx(0.0, abs=1e-6)
    assert float(r["c_pct"]) == pytest.approx(0.0, abs=1e-6)
    assert float(r["vol_per_atom_pct"]) == pytest.approx(0.0, abs=1e-6)
    assert float(r["cn_agreement"]) == pytest.approx(1.0, abs=1e-6)
    assert float(r["xrd_cosine"]) == pytest.approx(1.0, abs=1e-3)
    assert float(r["xrd_peak_mae_deg"]) == pytest.approx(0.0, abs=1e-6)


def test_2_lattice_plus_2pct(ref):
    r = compare(rocksalt(4.21 * 1.02), ref)
    assert float(r["a_pct"]) == pytest.approx(2.0, abs=1e-6)
    assert float(r["b_pct"]) == pytest.approx(2.0, abs=1e-6)
    assert float(r["c_pct"]) == pytest.approx(2.0, abs=1e-6)
    assert float(r["vol_per_atom_pct"]) == pytest.approx(6.121, abs=1e-2)
    assert float(r["density_pct"]) == pytest.approx(-5.768, abs=1e-2)
    # matcher ignores volume (scale=True): strict match still True
    assert bool(r["match_strict"]) is True
    # raw XRD collapses for a 2% lattice error; aligned XRD does not
    assert float(r["xrd_cosine"]) == pytest.approx(0.0, abs=1e-3)
    assert float(r["xrd_cosine_aligned"]) == pytest.approx(1.0, abs=1e-3)
    assert float(r["xrd_peak_mae_deg"]) == pytest.approx(1.306, abs=1e-2)


def test_3_lattice_minus_5pct(ref):
    r = compare(rocksalt(4.21 * 0.95), ref)
    assert float(r["a_pct"]) == pytest.approx(-5.0, abs=1e-6)
    assert float(r["vol_per_atom_pct"]) == pytest.approx(-14.263, abs=1e-2)
    assert float(r["density_pct"]) == pytest.approx(16.635, abs=1e-2)
    assert float(r["xrd_peak_mae_deg"]) == pytest.approx(2.703, abs=1e-2)


def test_4_zincblende_vs_wurtzite():
    zb = Structure.from_spacegroup(
        "F-43m", Lattice.cubic(5.41), ["Zn", "S"], [[0, 0, 0], [0.25, 0.25, 0.25]]
    )
    wz = Structure.from_spacegroup(
        "P6_3mc", Lattice.hexagonal(3.82, 6.26), ["Zn", "S"],
        [[1 / 3, 2 / 3, 0], [1 / 3, 2 / 3, 0.375]],
    )
    r = compare(zb, wz)
    assert r["sg_match"] is False
    assert bool(r["match_strict"]) is False
    assert bool(r["match_loose"]) is False
    # CN agreement and volume CANNOT detect the wrong polymorph
    assert float(r["cn_agreement"]) == pytest.approx(1.0, abs=1e-6)
    assert abs(float(r["vol_per_atom_pct"])) < 0.2


def test_5_different_composition(ref):
    nacl = Structure.from_spacegroup(
        "Fm-3m", Lattice.cubic(5.64), ["Na", "Cl"], [[0, 0, 0], [0.5, 0.5, 0.5]]
    )
    r = compare(nacl, ref)
    assert r["composition_match"] is False
    assert "match_strict" not in r


def test_6_rattled_supercell(ref):
    sc = ref.copy()
    sc.make_supercell([2, 2, 2])
    rng = np.random.default_rng(0)
    d = sc.copy()
    for i in range(len(d)):
        d.translate_sites([i], rng.normal(0, 0.03, 3), frac_coords=False)
    r = compare(d, ref)
    assert bool(r["match_strict"]) is True
    assert float(r["rms_strict"]) == pytest.approx(0.003, abs=1e-2)
    # noisy structure loses its space group at every tolerance
    sweep = sg_sweep(d)
    assert all(v[1] == "P1" for v in sweep.values())
    sg, run, ambiguous = stable_sg(d)
    # all tolerances agree on P1 -> not "ambiguous", but the SG is lost entirely
    assert sg == 1 and ambiguous is False


def test_7_axis_permutation():
    orth = Structure(
        Lattice.orthorhombic(3.0, 4.0, 5.0), ["Fe", "O"], [[0, 0, 0], [0.5, 0.5, 0.5]]
    )
    orth_sw = Structure(
        Lattice.orthorhombic(4.0, 3.0, 5.0), ["Fe", "O"], [[0, 0, 0], [0.5, 0.5, 0.5]]
    )
    r = compare(orth_sw, orth)
    assert r["composition_match"] is True
    assert r["sg_match"] is True
    assert bool(r["match_strict"]) is True
    assert float(r["a_pct"]) == pytest.approx(0.0, abs=1e-6)
    assert float(r["b_pct"]) == pytest.approx(0.0, abs=1e-6)
    assert float(r["c_pct"]) == pytest.approx(0.0, abs=1e-6)


# ---------------- classify_outcome ----------------

@pytest.fixture(scope="module")
def zn_polymorphs():
    zb = Structure.from_spacegroup(
        "F-43m", Lattice.cubic(5.41), ["Zn", "S"], [[0, 0, 0], [0.25, 0.25, 0.25]]
    )
    wz = Structure.from_spacegroup(
        "P6_3mc", Lattice.hexagonal(3.82, 6.26), ["Zn", "S"],
        [[1 / 3, 2 / 3, 0], [1 / 3, 2 / 3, 0.375]],
    )
    return zb, wz


def test_outcome_a_exact(zn_polymorphs):
    zb, wz = zn_polymorphs
    refs = [{"id": "ZB", "structure": zb, "is_target": True},
            {"id": "WZ", "structure": wz, "is_target": False}]
    label, _ = classify_outcome(zb, refs)
    assert label == "EXACT"


def test_outcome_b_wrong_polymorph(zn_polymorphs):
    zb, wz = zn_polymorphs
    refs = [{"id": "ZB", "structure": zb, "is_target": False},
            {"id": "WZ", "structure": wz, "is_target": True}]
    label, _ = classify_outcome(zb, refs)
    assert label == "WRONG-POLYMORPH"


def test_outcome_c_good(zn_polymorphs):
    zb, wz = zn_polymorphs
    zb105 = Structure.from_spacegroup(
        "F-43m", Lattice.cubic(5.41 * 1.025), ["Zn", "S"],
        [[0, 0, 0], [0.25, 0.25, 0.25]],
    )
    refs = [{"id": "ZB", "structure": zb, "is_target": True},
            {"id": "WZ", "structure": wz, "is_target": False}]
    label, _ = classify_outcome(zb105, refs)
    assert label == "GOOD"


def test_outcome_d_loose_only(zn_polymorphs):
    zb, wz = zn_polymorphs
    rs = Structure.from_spacegroup(
        "Fm-3m", Lattice.cubic(5.1), ["Zn", "S"], [[0, 0, 0], [0.5, 0.5, 0.5]]
    )
    refs = [{"id": "ZB", "structure": zb, "is_target": True},
            {"id": "WZ", "structure": wz, "is_target": False}]
    label, _ = classify_outcome(rs, refs)
    assert label == "LOOSE-ONLY"   # loose matcher false-positives across structure types


def test_outcome_e_wrong_lattice(zn_polymorphs):
    zb, wz = zn_polymorphs
    zb12 = Structure.from_spacegroup(
        "F-43m", Lattice.cubic(5.41 * 1.06), ["Zn", "S"],
        [[0, 0, 0], [0.25, 0.25, 0.25]],
    )
    refs = [{"id": "ZB", "structure": zb, "is_target": True},
            {"id": "WZ", "structure": wz, "is_target": False}]
    label, _ = classify_outcome(zb12, refs)
    assert label == "RIGHT-TOPOLOGY-WRONG-LATTICE"
