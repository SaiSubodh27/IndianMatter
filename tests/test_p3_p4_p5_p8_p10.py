"""P3/P4/P5/P8/P10 acceptance tests.

Run: python -m pytest tests/test_p3_p4_p5_p8_p10.py -v
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "cif_generator"))

from cif_pipeline import recognition_llm  # noqa: E402
from cif_pipeline.orchestrator import _pick_by_policy  # noqa: E402
from cif_pipeline.symmetry_utils import sg_sweep, stable_sg  # noqa: E402
from cif_pipeline.validate import validate_structure  # noqa: E402
from cif_pipeline.models import RecognitionResult  # noqa: E402
from pymatgen.core import Lattice, Structure  # noqa: E402


def _nacl():
    return Structure.from_spacegroup("Fm-3m", Lattice.cubic(5.64),
                                     ["Na", "Cl"], [[0, 0, 0], [0.5, 0.5, 0.5]])


# ---------------- P4: validation gate ----------------

def test_validate_good_structure_passes():
    rep = validate_structure(_nacl())
    assert rep.passed, rep.to_markdown()
    checks = {i.check for i in rep.items}
    assert {"is_ordered", "min_interatomic_distance", "occupancy_sum",
            "charge_balance", "symmetry_sweep", "volume_per_atom",
            "cif_roundtrip"} <= checks


def test_validate_overlapping_atoms_fail():
    s = _nacl()
    # shove a site almost onto another (fractional move along x)
    s.translate_sites([1], [0.45, 0.0, 0.0])
    rep = validate_structure(s)
    item = next(i for i in rep.items if i.check == "min_interatomic_distance")
    assert item.status == "fail"
    assert not rep.passed


def test_validate_composition_drift_fail():
    rep = validate_structure(_nacl(), target_composition="KCl2", tol=0.03)
    item = next(i for i in rep.items if i.check == "composition_drift")
    assert item.status == "fail"


def test_validate_disordered_warns_is_ordered():
    dis = Structure.from_spacegroup("Fm-3m", Lattice.cubic(4.2),
                                    [{"Na": 0.5, "K": 0.5}], [[0, 0, 0]])
    rep = validate_structure(dis, check_roundtrip=False)
    item = next(i for i in rep.items if i.check == "is_ordered")
    assert item.status == "warn"


# ---------------- P8: symmetry sweep ----------------

def test_stable_sg_rocksalt_not_ambiguous():
    sym, num, amb = stable_sg(_nacl())
    assert sym == "Fm-3m" and num == 225 and amb is False


def test_sg_sweep_distorted_is_ambiguous():
    s = _nacl()
    s.apply_strain([[0.02, 0.004, 0.0], [0.0, 0.01, 0.0], [0.0, 0.0, -0.01]])
    _, _, amb = stable_sg(s)
    assert amb is True


# ---------------- P3: LLM fallback ----------------

def test_llm_disabled_by_default(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("LLM_RECOGNITION", raising=False)
    monkeypatch.setenv("LLM_API_BASE", "https://api.groq.com/openai/v1")
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-oss-120b")
    assert recognition_llm.llm_enabled() is False


def test_llm_hallucinated_formula_rejected(monkeypatch):
    monkeypatch.setenv("LLM_RECOGNITION", "on")
    monkeypatch.setenv("LLM_API_BASE", "https://fake.test/v1")
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setattr(recognition_llm, "_call_llm",
                        lambda prompt: '{"formula": "Xx2O3", "confidence": 0.9, "reason": "r"}')
    assert recognition_llm.llm_resolve("weird junk name") is None


def test_llm_invalid_json_rejected(monkeypatch):
    monkeypatch.setenv("LLM_RECOGNITION", "on")
    monkeypatch.setenv("LLM_API_BASE", "https://fake.test/v1")
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setattr(recognition_llm, "_call_llm", lambda prompt: "no json here at all")
    assert recognition_llm.llm_resolve("weird junk name") is None


def test_llm_valid_json_accepted_and_needs_confirmation(monkeypatch):
    monkeypatch.setenv("LLM_RECOGNITION", "on")
    monkeypatch.setenv("LLM_API_BASE", "https://fake.test/v1")
    monkeypatch.setenv("LLM_MODEL", "fake")
    monkeypatch.setattr(recognition_llm, "_call_llm",
                        lambda prompt: '{"formula": "MgAl2O4", "confidence": 0.93, "reason": "spinel"}')
    res = recognition_llm.llm_resolve("magnesium aluminate spinel")
    assert res and res["formula"] == "MgAl2O4"
    assert res["source"] == "llm_suggested" and res["needs_confirmation"] is True


def test_recognition_llm_flag_off_byte_identical(monkeypatch):
    """Regression: with the flag off, the LLM HTTP client is never invoked."""
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("LLM_RECOGNITION", raising=False)
    called = {"n": 0}

    def _no_http(prompt):
        called["n"] += 1
        return "{}"

    monkeypatch.setattr(recognition_llm, "_call_llm", _no_http)
    from cif_pipeline.recognition import recognize_compound_formula
    r = recognize_compound_formula("qqqzzz unresolvable junk 999", ask_user=None)
    assert r.success is False and called["n"] == 0


# ---------------- P5: ordering disordered output ----------------

def test_ordering_transformation_produces_ordered_cell():
    """P5 core mechanism: VCA average -> ordered supercell via Ewald enum."""
    from pymatgen.transformations.advanced_transformations import (
        OrderDisorderedStructureTransformation,
    )
    s = Structure.from_spacegroup("Fm-3m", Lattice.cubic(4.2),
                                  [{"Na+": 0.5, "K+": 0.5}], [[0, 0, 0]])
    assert not s.is_ordered                      # VCA average in, ordered cell out
    o = OrderDisorderedStructureTransformation().apply_transformation(s)
    assert o.is_ordered and len(o) >= len(s)


# ---------------- P10: polymorph policy ----------------

def _fake_cands():
    from pymatgen.core import Structure
    s = _nacl()
    a = type("C", (), {})()
    a.source, a.record_id, a.formula, a.space_group = "MP", "mp-1", "TiO2", "P42/mnm"
    a.structure, a.is_theoretical = s, None
    a.extra = {"energy_above_hull": 0.0}
    b = type("C", (), {})()
    b.source, b.record_id, b.formula, b.space_group = "MP", "mp-2", "TiO2", "I41/amd"
    b.structure, b.is_theoretical = s, None
    b.extra = {"energy_above_hull": 0.03}
    c = type("C", (), {})()
    c.source, c.record_id, c.formula, c.space_group = "COD", "cod-9", "TiO2", "Pbca"
    c.structure, c.is_theoretical = s, True
    c.extra = {"energy_above_hull": 0.001}
    return [a, b, c]


def test_policy_ask_never_autopicks():
    assert _pick_by_policy(_fake_cands(), "ask") == (None, None)


def test_policy_lowest_ehull():
    best, reason = _pick_by_policy(_fake_cands(), "lowest_ehull")
    assert best.record_id == "mp-1" and "e_hull" in reason


def test_policy_experimental_first_skips_theoretical():
    best, reason = _pick_by_policy(_fake_cands(), "experimental_first")
    assert best.record_id == "mp-1" and best.is_theoretical is not True
