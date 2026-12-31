"""Flag plumbing test for disable_db_search (validation brief rule 1).

Proves: with disable_db_search=True neither the result cache nor the external
search is touched; with False both ARE touched. No heavy generation happens
(max_iterations=0 short-circuits the loop).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "cif_generator"))

import cif_pipeline.orchestrator as orch
from cif_pipeline.models import CompoundQuery

calls = {"cache_get": 0, "external": 0, "cache_put": 0}



def spy_cache_get(key):
    calls["cache_get"] += 1
    return None


def spy_cache_put(key, result):
    calls["cache_put"] += 1
    return False


def spy_external(*a, **k):
    calls["external"] += 1
    return None, []


def boom(*a, **k):
    raise AssertionError("NETWORK/CACHE TOUCHED while disable_db_search=True")


def reset():
    for k in calls:
        calls[k] = 0


def test_db_search_flags():
    from unittest.mock import patch
    with patch.object(orch, "cache_get", boom), \
         patch.object(orch, "cache_put", boom), \
         patch.object(orch, "search_external_databases", boom):
        # ---- 1. leave-out ON: any cache read or external call must explode ----
        r1 = orch.run_pipeline(CompoundQuery(raw_input="NaCl"),
                               disable_db_search=True, max_iterations=0)
        trace1 = r1.trace or []
        assert any("disable_db_search" in str(s) for s in trace1), trace1
        assert not any("S5_external_search" == s.get("step") and s.get("status") == "fail"
                       for s in trace1 if isinstance(s, dict)), "external search failed instead of being skipped"
        print("PASS 1: disable_db_search=True -> no cache read/write, no external call")
        print("        trace notes:",
              [s.get("message") for s in trace1 if isinstance(s, dict)
               and s.get("step") in ("S5_cache", "S5_external_search")])

        # ---- 2. leave-out OFF: cache and external search ARE consulted ----
        orch.cache_get = spy_cache_get
        orch.cache_put = spy_cache_put
        orch.search_external_databases = spy_external
        reset()
        r2 = orch.run_pipeline(CompoundQuery(raw_input="NaCl"),
                               disable_db_search=False, max_iterations=0)
        assert calls["cache_get"] >= 1, calls
        assert calls["external"] >= 1, calls
        print(f"PASS 2: disable_db_search=False -> cache_get={calls['cache_get']} "
              f"external={calls['external']} (both consulted)")

        # ---- 3. default value is False (backward compatible) ----
        import inspect
        sig = inspect.signature(orch.run_pipeline)
        assert sig.parameters["disable_db_search"].default is False
        print("PASS 3: default disable_db_search=False")

        print("ALL PLUMBING TESTS PASS")


if __name__ == "__main__":
    test_db_search_flags()
