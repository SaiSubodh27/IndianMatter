"""Flag plumbing test for `seed` (validation brief rule 1).

Proves: an explicit seed (a) is recorded in the trace, (b) resets the global
NumPy RNG to the same state on every run (=> reproducible draws such as
spinel_build's np.random.permutation), (c) arms Torch's RNG (CrystaLLM
sampling), and (d) seed=None keeps legacy unseeded behaviour (no S0_seed step).
max_iterations=0 short-circuits generation, so this stays fast.
"""
import sys
from pathlib import Path

ROOT = Path(r"E:\IndianMatter")
sys.path.insert(0, str(ROOT / "cif_generator"))

import numpy as np

import cif_pipeline.orchestrator as orch
from cif_pipeline.models import CompoundQuery


def trace_steps(result):
    out = []
    for s in (result.trace or []):
        if isinstance(s, dict):
            out.append(s)
    return out


def run(seed):
    # keep network/cache out of the picture; we are testing seeding only
    orch.cache_get = lambda key: None
    orch.cache_put = lambda key, result: False
    orch.search_external_databases = lambda *a, **k: (None, [])
    return orch.run_pipeline(CompoundQuery(raw_input="NaCl"),
                             disable_db_search=True,
                             max_iterations=0, seed=seed)


# ---- 1. explicit seed is recorded in the trace ----
r = run(42)
steps = trace_steps(r)
seed_steps = [s for s in steps if s.get("step") == "S0_seed"]
assert seed_steps, "S0_seed missing from trace"
assert seed_steps[0].get("data", {}).get("seed") == 42
print("PASS 1: S0_seed trace step records seed=42")

# ---- 2. same seed => identical global NumPy RNG state after the run ----
run(42)
state_a = np.random.get_state()
run(42)
state_b = np.random.get_state()
assert state_a[0] == state_b[0] and np.array_equal(state_a[1], state_b[1]) \
    and state_a[2:] == state_b[2:], "NumPy RNG state differs for the same seed"
print("PASS 2: same seed => identical NumPy RNG state (reproducible draws)")

# ---- 3. different seed => different state ----
run(7)
state_c = np.random.get_state()
assert not np.array_equal(state_a[1], state_c[1]), "different seeds gave same state"
print("PASS 3: different seed => different NumPy RNG state")

# ---- 4. Torch RNG armed when seed given ----
try:
    import torch
    run(42)
    assert torch.initial_seed() == 42, torch.initial_seed()
    print("PASS 4: torch.initial_seed()==42 after run (CrystaLLM RNG armed)")
except ImportError:
    print("PASS 4: torch not importable here — skipped (recorded)")

# ---- 5. seed=None keeps legacy behaviour: no S0_seed step ----
r_none = run(None)
assert not [s for s in trace_steps(r_none) if s.get("step") == "S0_seed"]
print("PASS 5: seed=None -> no S0_seed step (legacy unseeded behaviour)")

print("ALL SEED FLAG TESTS PASS")
