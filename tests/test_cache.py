"""P2 acceptance tests - cache-first lookup (internal DB removed).

Run: python -m pytest tests/test_cache.py -v
"""
import os
import sys
from unittest.mock import patch

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "cif_generator"))

from cif_pipeline import cache as cache_mod  # noqa: E402
from cif_pipeline.cache import cache_key, cache_get, cache_put, stats  # noqa: E402
from cif_pipeline.models import CompoundQuery, PipelineResult, SearchMatch  # noqa: E402
from cif_pipeline.orchestrator import run_pipeline  # noqa: E402
from pymatgen.core import Lattice, Structure  # noqa: E402


@pytest.fixture()
def clean_cache(monkeypatch):
    monkeypatch.setenv("CIF_CACHE", "on")
    # Isolate each test from the application's in-memory and persistent caches.
    monkeypatch.setattr(cache_mod, "_L1", None)
    monkeypatch.setattr(cache_mod, "_mongo_collection", lambda: None)


def _nacl_match():
    nacl = Structure.from_spacegroup(
        "Fm-3m", Lattice.cubic(5.64), ["Na", "Cl"], [[0, 0, 0], [0.5, 0.5, 0.5]]
    )
    return SearchMatch(source="MP", record_id="mp-2280", structure=nacl,
                       space_group="Fm-3m", formula="NaCl",
                       source_url="https://example.test/mp-2280")


def test_second_call_makes_zero_external_calls(clean_cache):
    """Same request twice -> external search called exactly ONCE; second
    result is served from cache with the S5_cache hit flag."""
    calls = {"n": 0}

    def _fake_ext(*args, **kwargs):
        calls["n"] += 1
        m = _nacl_match()
        return m, [m]

    with patch("cif_pipeline.orchestrator.search_external_databases", side_effect=_fake_ext):
        first = run_pipeline(CompoundQuery(raw_input="NaCl"), ask_user=lambda *a, **k: None)
        second = run_pipeline(CompoundQuery(raw_input="NaCl"), ask_user=lambda *a, **k: None)

    assert calls["n"] == 1, f"external search called {calls['n']} times"
    assert first.source == "existing_MP"
    assert second.source == "existing_MP"
    assert second.cif_string == first.cif_string
    assert second.is_ordered == first.is_ordered is True
    assert second.relaxation_status == first.relaxation_status
    assert second.validation_report == first.validation_report
    s5 = [s for s in second.trace if s["step"] == "S5_cache"][-1]
    assert s5["data"]["hit"] is True


def test_version_bump_invalidates_entries(clean_cache, monkeypatch):
    """Bumping PIPELINE_VERSION changes the key -> old entries unreachable."""
    key_v1 = cache_key("Fe2O3", None, {"sg": None})
    monkeypatch.setattr(cache_mod, "PIPELINE_VERSION", "9.9.9")
    key_v2 = cache_key("Fe2O3", None, {"sg": None})
    assert key_v1 != key_v2


def test_failed_results_not_stored(clean_cache):
    """source=='failed' or missing cif_string are never cached."""
    assert cache_put("k1", PipelineResult(cif_string=None, source="failed")) is False
    assert cache_put("k2", PipelineResult(cif_string="data_x", source="failed")) is False
    assert cache_get("k1") is None and cache_get("k2") is None


def test_unreliable_flag_preserved(clean_cache):
    """is_reliable=False is stored WITH the flag, never laundered to True."""
    res = PipelineResult(cif_string="data_test", source="generated_undoped",
                         is_reliable=False)
    assert cache_put("unrel", res) is True
    entry = cache_get("unrel")
    assert entry is not None and entry["is_reliable"] is False


def test_cache_disabled_env(clean_cache, monkeypatch):
    """CIF_CACHE=off -> no reads, no writes."""
    monkeypatch.setenv("CIF_CACHE", "off")
    res = PipelineResult(cif_string="data_test", source="existing_MP")
    assert cache_put("off", res) is False
    assert cache_get("off") is None
    assert stats()["cache_enabled"] is False


@pytest.mark.parametrize("option", [
    {"ordered_output": False},
    {"n_configs": 3},
    {"polymorph_policy": "lowest_ehull"},
    {"mace_model_path": "alternate.model"},
])
def test_changed_output_options_do_not_reuse_cache(clean_cache, option):
    match = _nacl_match()
    with patch("cif_pipeline.orchestrator.search_external_databases", return_value=(match, [match])) as search:
        run_pipeline(CompoundQuery(raw_input="NaCl"))
        run_pipeline(CompoundQuery(raw_input="NaCl"), **option)
    assert search.call_count == 2
