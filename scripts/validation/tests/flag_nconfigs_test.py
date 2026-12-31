"""Flag plumbing test for `n_configs` (validation brief rule 1, Mode C).

Part A: proves pymatgen's OrderDisorderedStructureTransformation really returns
        up to K configurations as dicts with {structure, energy} (Ewald), and
        that they are energy-ranked — this is the API assumption the flag rests on.
Part B: runs the real doped branch of run_pipeline with n_configs=3 (parent
        search, MACE relaxation and cache/network patched out) and checks the
        new response fields: enumerated_configs (<= K), vca_cif_string, and the
        S9_ordering trace line.
"""
import sys
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "cif_generator"))

from pymatgen.core import Lattice, Structure

import cif_pipeline.orchestrator as orch
from cif_pipeline.models import CompoundQuery


def disordered_cell():
    # two identical mixed sites: the group totals per species are integral
    # (Na=1, K=1), which is what pymatgen's compatibility check requires —
    # a single 0.5/0.5 site raises "Occupancy fractions not consistent".
    # Species must carry oxidation states (the transformation reads oxi_state).
    return Structure(
        Lattice.cubic(4.0),
        [{"Na+": 0.5, "K+": 0.5}, {"Na+": 0.5, "K+": 0.5}, {"Cl-": 1.0}],
        [[0, 0, 0], [0.5, 0.5, 0.5], [0.5, 0.5, 0]],
    )


# ---------------- Part A: pymatgen ranked-list API shape ----------------
def test_a_ranked_api_shape():
    from pymatgen.transformations.advanced_transformations import (
        OrderDisorderedStructureTransformation,
    )
    t = OrderDisorderedStructureTransformation()
    ranked = t.apply_transformation(disordered_cell(), return_ranked_list=3)
    assert isinstance(ranked, list) and 1 <= len(ranked) <= 3, ranked
    for entry in ranked:
        assert isinstance(entry, dict), type(entry)
        assert "structure" in entry, entry.keys()
        assert isinstance(entry["structure"], Structure)
        assert entry["structure"].is_ordered, "ranked config is not ordered"
    energies = [e.get("energy") for e in ranked]
    if all(e is not None for e in energies):
        assert energies == sorted(energies), f"not Ewald-ranked: {energies}"
    print(f"PASS A: ranked API returns {len(ranked)} ordered config(s), "
          f"energies={energies}")


# ---------------- Part B: integration through the doped branch ----------------
@patch("cif_pipeline.orchestrator.search_external_databases", new=None)
@patch("cif_pipeline.orchestrator.cache_get", new=None)
@patch("cif_pipeline.orchestrator.cache_put", new=None)
@patch("cif_pipeline.orchestrator.resolve_parent_structure", new=None)
@patch("cif_pipeline.orchestrator.apply_doping_with_validation", new=None)
@patch("cif_pipeline.orchestrator.relax_with_mace", new=None)
def test_b_n_configs_in_pipeline():
    K = 3
    parent = Structure.from_spacegroup(
        "Pm-3m", Lattice.cubic(3.9), ["La", "Mn", "O"],
        [[0, 0, 0], [0.5, 0.5, 0.5], [0, 0.5, 0.5]],
    )
    parent.make_supercell([2, 2, 2])          # 8 La sites -> integral ordering possible

    # --- patch out network / cache / MACE / the doping engine itself ------
    # (the flag under test is the ordering/n_configs path; the doping engine's
    # plain-vs-oxi parent tension is a pre-existing finding recorded separately)
    orch.search_external_databases = lambda *a, **k: (None, [])
    orch.cache_get = lambda key: None
    orch.cache_put = lambda key, result: False
    orch.resolve_parent_structure = lambda *a, **k: parent.copy()

    def fake_doping(parent_structure, spec, ask_user):
        # VCA-like disordered structure WITH oxidation states (Ewald needs
        # charges): every La site -> La0.75/Sr0.25; group totals are integral
        # (La=6, Sr=2 over 8 sites), so OrderDisordered can enumerate.
        from cif_pipeline.models import DopedStructureValidation
        s = parent_structure.copy()
        s.add_oxidation_state_by_element({"La": 3, "Mn": 3, "O": -2})
        for i, site in enumerate(s):
            if site.specie.symbol == "La":
                s.replace(i, {"La3+": 0.75, "Sr2+": 0.25})
        return s, DopedStructureValidation(
            is_valid=True, occupancy_sum_ok=True, occupancy_sum=1.0,
            bond_length_ok=True, notes="test fixture")

    orch.apply_doping_with_validation = fake_doping

    def fake_relax(structure, mace_model_path):
        return SimpleNamespace(
            converged=True, structure=structure, energy=-10.0, max_force=0.01,
            final_space_group="Pm-3m", relaxation_skipped=False,
        )

    orch.relax_with_mace = fake_relax

    ask = lambda q, options=None: None         # non-blocking, never guesses
    result = orch.run_pipeline(
        CompoundQuery(raw_input="La0.75Sr0.25MnO3"),
        ask_user=ask, max_iterations=0, n_configs=K, seed=0,
        ordered_output=True, disable_db_search=True,
    )

    steps = [s for s in (result.trace or []) if isinstance(s, dict)]
    order_steps = [s for s in steps if s.get("step") == "S9_ordering"]

    if result.source == "failed":
        raise AssertionError(f"pipeline failed before ordering: {result.notes}")

    # vca_cif_string: pre-ordering average structure must be carried through
    assert result.vca_cif_string, "vca_cif_string missing"
    vca = Structure.from_str(result.vca_cif_string, fmt="cif")
    assert not vca.is_ordered, "vca_cif_string should be the DISORDERED average"

    if result.enumerated_configs is None:
        # the fallback path was already proven in the pre-oxi run; with charges
        # present the full n_configs path must succeed — otherwise it's a bug.
        raise AssertionError(
            f"n_configs=3 did not enumerate; trace: "
            f"{[s.get('message') for s in order_steps]}")

    cfgs = result.enumerated_configs
    assert 1 <= len(cfgs) <= K, f"expected <= {K} configs, got {len(cfgs)}"
    ranks = [c["rank"] for c in cfgs]
    assert ranks == list(range(1, len(cfgs) + 1)), ranks
    for c in cfgs:
        st = Structure.from_str(c["cif_string"], fmt="cif")
        assert st.is_ordered, "enumerated config is not ordered"
    energies = [c["ewald_energy"] for c in cfgs]
    if all(e is not None for e in energies):
        assert energies == sorted(energies), f"configs not Ewald-ranked: {energies}"
    assert any("config(s) enumerated" in (s.get("message") or "") for s in order_steps), \
        [s.get("message") for s in order_steps]
    assert result.representation == "ordered", result.representation
    assert result.is_ordered is True

    print(f"PASS B: enumerated {len(cfgs)}/{K} ordered configs, "
          f"energies={energies}, vca_cif_string present, "
          f"representation={result.representation}")


if __name__ == "__main__":
    test_a_ranked_api_shape()
    test_b_n_configs_in_pipeline()
    print("ALL n_configs FLAG TESTS PASS")
