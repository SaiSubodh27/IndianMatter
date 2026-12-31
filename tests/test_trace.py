"""P1 acceptance tests - per-step trace and error codes in run_pipeline().

Run: python -m pytest tests/test_trace.py -v
"""
import os
import sys
from unittest.mock import patch

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "cif_generator"))

from cif_pipeline.models import CompoundQuery, SearchMatch  # noqa: E402
from cif_pipeline.orchestrator import run_pipeline  # noqa: E402
from cif_pipeline.trace import ErrorCode, Trace, StepRecord, PipelineError  # noqa: E402
from pymatgen.core import Lattice, Structure  # noqa: E402


def _steps(result):
    return {s["step"]: s for s in result.trace}


def test_empty_formula_fails_s1_with_e101():
    """Empty input -> S1_input_guard fail, code E101."""
    result = run_pipeline(CompoundQuery(raw_input=""), ask_user=lambda *a, **k: None)
    assert result.source == "failed"
    steps = _steps(result)
    assert steps["S1_input_guard"]["status"] == "fail"
    assert steps["S1_input_guard"]["code"] == ErrorCode.E101.value
    assert steps["S1_input_guard"]["ms"] >= 0


def test_fictitious_element_fails_s2_with_e201():
    """'Xx2O3' (fictitious element Xx) -> S2_recognition fail, code E201."""
    result = run_pipeline(CompoundQuery(raw_input="Xx2O3"), ask_user=lambda *a, **k: None)
    assert result.source == "failed"
    steps = _steps(result)
    assert steps["S1_input_guard"]["status"] == "ok"
    assert steps["S2_recognition"]["status"] == "fail"
    assert steps["S2_recognition"]["code"] == ErrorCode.E201.value


def test_successful_db_hit_all_steps_ok_with_timings(monkeypatch):
    """Mocked external DB hit -> every recorded step is ok and has ms > 0."""
    monkeypatch.setenv("CIF_CACHE", "off")
    nacl = Structure.from_spacegroup(
        "Fm-3m", Lattice.cubic(5.64), ["Na", "Cl"], [[0, 0, 0], [0.5, 0.5, 0.5]]
    )
    match = SearchMatch(
        source="MP", record_id="mp-2280", structure=nacl,
        space_group="Fm-3m", formula="NaCl", source_url="https://example.test/mp-2280",
    )

    def _fake_ext_search(*args, **kwargs):
        return match, [match]

    with patch("cif_pipeline.orchestrator.search_external_databases", side_effect=_fake_ext_search):
        result = run_pipeline(CompoundQuery(raw_input="NaCl"), ask_user=lambda *a, **k: None)

    assert result.source == "existing_MP"
    steps = _steps(result)
    for name in ("S1_input_guard", "S2_recognition", "S3_classification",
                 "S4_normalization", "S5_external_search"):
        assert name in steps, f"missing step {name} in {list(steps)}"
        assert steps[name]["status"] == "ok", name
        assert steps[name]["ms"] > 0, name


def test_trace_module_basics():
    """Trace/StepRecord/PipelineError unit behaviour."""
    t = Trace()
    with pytest.raises(PipelineError) as exc_info:
        with traced_cm(t, "S1_test"):
            raise PipelineError(ErrorCode.E101, "S1_test", "boom")
    assert t.steps[-1].status == "fail"
    assert t.steps[-1].code == ErrorCode.E101.value
    assert exc_info.value.code is ErrorCode.E101

    with traced_cm(t, "S2_test") as step:
        step.data["k"] = "v"
    assert t.steps[-1].status == "ok"
    assert t.steps[-1].data == {"k": "v"}
    assert isinstance(t.to_json(), list) and len(t.to_json()) == 2
    assert isinstance(t.total_ms(), float)


def traced_cm(trace, step_name):
    """Import-time indirection so the module import above stays at top."""
    from cif_pipeline.trace import traced
    return traced(step_name, trace)
