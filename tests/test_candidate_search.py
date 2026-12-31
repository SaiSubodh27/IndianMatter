import pytest
import sys
from pathlib import Path
from types import SimpleNamespace
from pymatgen.core import Lattice, Structure

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cif_generator"))
from cif_pipeline.candidate_search import select_candidate
from cif_pipeline.recognition_llm import llm_enabled, llm_settings
from cif_pipeline.models import CompoundQuery, DopingSpec


def test_exact_supercell_and_preserved_composition():
    base = Structure(Lattice.cubic(4.2), [{"Mg": 0.5, "Ni": 0.5}, "O"],
                     [[0, 0, 0], [0.5, 0.5, 0.5]])
    reps, info = select_candidate(base, "Mg", "Ni")
    assert info["supercell_multiplier"] == 2
    assert reps[0].structure.is_ordered
    assert reps[0].structure.composition.get_el_amt_dict() == {"Mg": 1, "Ni": 1, "O": 2}
    assert not base.is_ordered


def test_reject_other_fractional_species():
    base = Structure(Lattice.cubic(4), [{"Mg": 0.5, "Co": 0.5}, "O"],
                     [[0, 0, 0], [0.5, 0.5, 0.5]])
    with pytest.raises(ValueError, match="multiple or incomplete"):
        select_candidate(base, "Mg", "Ni")


def test_pipeline_uses_candidate_search(monkeypatch):
    from cif_pipeline import orchestrator
    monkeypatch.setenv("LLM_RECOGNITION", "off")
    parent = Structure(Lattice.cubic(4.2), ["Mg", "O"],
                       [[0, 0, 0], [0.5, 0.5, 0.5]])
    spec = DopingSpec("MgO", "Mg", "Ni", 0.5)
    monkeypatch.setattr(orchestrator, "classify_compound", lambda *a, **k: (True, spec))
    monkeypatch.setattr(orchestrator, "resolve_parent_structure", lambda *a, **k: parent)
    monkeypatch.setattr(orchestrator, "relax_with_mace", lambda s, *a, **k: SimpleNamespace(
        structure=s, converged=True, relaxation_skipped=True, max_force=0.0, energy=None))
    result = orchestrator.run_pipeline(CompoundQuery(raw_input="Mg0.5Ni0.5O"),
                                       disable_db_search=True, seed=3)
    steps = {step["step"]: step for step in result.trace}
    assert steps["S9_candidate_search"]["status"] == "ok"
    assert result.vca_cif_string and result.cif_string and result.is_ordered


def test_export_gate_rejects_wrong_composition_and_fractional_output():
    from pymatgen.core import Composition
    from cif_pipeline.candidate_search import checked_cif
    base = Structure(Lattice.cubic(4.2), [{"Mg": .5, "Ni": .5}, "O"],
                     [[0, 0, 0], [.5, .5, .5]])
    assert checked_cif(base, base.composition, require_ordered=False)
    with pytest.raises(ValueError, match="fractional"):
        checked_cif(base, base.composition)
    with pytest.raises(ValueError, match="composition"):
        checked_cif(base, Composition("MgO"), require_ordered=False)


def test_classification_conflict_is_reported(monkeypatch):
    from cif_pipeline import recognition_llm as llm
    monkeypatch.setenv("LLM_RECOGNITION", "on")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setenv("LLM_API_KEY", "test")
    monkeypatch.setenv("LLM_CLASSIFICATION_CHECK", "on")
    monkeypatch.setattr(llm, "_call_llm", lambda *a, **k: '{"is_doped": true, "reason": "substitution", "suggestions": []}')
    assert llm.review_classification("input", "MgO", False)["status"] == "conflict"


@pytest.mark.parametrize("provider,base", [
    ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai"),
    ("grok", "https://api.grok.com/v1"),
])
def test_provider_configuration(monkeypatch, provider, base):
    monkeypatch.delenv("LLM_API_BASE", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv("LLM_MODEL", "configured-model")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_RECOGNITION", "on")
    assert llm_settings() == (base, "configured-model", "test-key")
    assert llm_enabled()
    monkeypatch.delenv("LLM_API_KEY")
    assert not llm_enabled()


def test_candidate_review_is_advisory_and_rejects_invented_ids(monkeypatch):
    from cif_pipeline import recognition_llm as llm
    monkeypatch.setenv("LLM_RECOGNITION", "on")
    monkeypatch.setenv("LLM_CANDIDATE_REVIEW", "on")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setenv("LLM_API_KEY", "test")
    base = Structure(Lattice.cubic(4), ["Ni", "O"], [[0, 0, 0], [.5, .5, .5]])
    reps = [SimpleNamespace(structure=base, score=0.2)]
    monkeypatch.setattr(llm, "_call_llm", lambda *a, **k: '{"candidate_id": 9, "reason": "x", "limitations": []}')
    assert llm.review_candidates(reps, {}, "Ni")["status"] == "unavailable"
    monkeypatch.setattr(llm, "_call_llm", lambda *a, **k: '{"candidate_id": 1, "reason": "lowest score", "limitations": ["No energy"]}')
    assert llm.review_candidates(reps, {}, "Ni")["candidate_id"] == 1
