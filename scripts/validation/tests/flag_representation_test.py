"""Flag plumbing test for `representation` (validation brief rule 1, Mode C2).

Route B (doped-cif, real general path, isovalent host): with
representation in {vca, enumeration, sqs, ewald_mc} the non-spinel path
re-decorates the plan's build through the intended engines
(make_vca / build_enumerate / build_sqs / ewald_monte_carlo) and returns up to
K=3 configs in `cifs` plus `representation_outputs` provenance.

Route A (generate): the same sweep on the orchestrator's doped branch returns
the configurations in `enumerated_configs` (best first), carries
`vca_cif_string`, bypasses the result cache, and records S9_representation.

Honest-failure checks: unknown value -> unsupported; missing
host_site_species -> needs_input; spinel host -> unsupported; undoped input
-> failed with an explanation; aliovalent non-spinel (Sm:CeO2) -> needs_input
with the charge-compensation question (pre-existing pipeline behaviour,
recorded as a finding — not "fixed" by the flag).
"""
import sys
from unittest.mock import patch
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "cif_generator"))

from pymatgen.core import Lattice, Structure

from cif_pipeline.dopant_pipeline import DopantRequest, generate_doped_cif

REPS = ("vca", "enumeration", "sqs", "ewald_mc")


def batio3_parent() -> Structure:
    # cubic perovskite, 5-atom cell (isovalent Sr -> Ba: no charge question)
    return Structure.from_spacegroup(
        "Pm-3m", Lattice.cubic(4.01), ["Ba", "Ti", "O"],
        [[0, 0, 0], [0.5, 0.5, 0.5], [0.5, 0.5, 0.0]],
    )


def ceo2_parent() -> Structure:
    return Structure.from_spacegroup(
        "Fm-3m", Lattice.cubic(5.41), ["Ce", "O"],
        [[0, 0, 0], [0.25, 0.25, 0.25]],
    )


def req(rep, **kw):
    base = dict(
        host_formula="BaTiO3", dopant_element="Sr", dopant_fraction=0.5,
        host_site_species="Ba", representation=rep, seed=0,
    )
    base.update(kw)
    return DopantRequest(**base)


# ---- 1. route B: all four representations end-to-end -------------------------
def test_route_b_all_four():
    for rep in REPS:
        print(f"... route B {rep}", flush=True)
        t0 = time.perf_counter()
        res = generate_doped_cif(req(rep), parent=batio3_parent())
        dt = time.perf_counter() - t0
        assert res.status == "ok", f"{rep}: status={res.status} notes={res.notes} ({dt:.1f}s)"
        assert res.representation == rep, (rep, res.representation)
        assert res.best_cif and "_atom_site" in res.best_cif, f"{rep}: no CIF"
        out = (res.provenance or {}).get("representation_outputs")
        assert out, f"{rep}: representation_outputs provenance missing"
        assert out.get("request_representation") == rep
        assert out.get("k_requested") == 3
        assert out.get("n_configs") == len(res.cifs) >= 1
        assert out.get("engine") in ("make_vca", "build_enumerate",
                                     "build_sqs", "ewald_monte_carlo"), out
        for c in res.checks:
            assert c.status == "pass", f"{rep}: roundtrip {c.status}: {c.detail}"
        if rep == "vca":
            assert len(res.cifs) == 1, "vca must be a single average (K n/a)"
            assert "_atom_site_occupancy" in res.best_cif
        else:
            assert 1 <= len(res.cifs) <= 3, (rep, len(res.cifs))
            for cif in res.cifs:
                assert Structure.from_str(cif, fmt="cif").is_ordered, \
                    f"{rep}: config not ordered"
        print(f"PASS route B {rep}: {len(res.cifs)} cfg {dt:.1f}s "
              f"engine={out.get('engine')} notes={res.notes[:90]}", flush=True)


# ---- 2. route A: the same sweep through run_pipeline -------------------------
def _patch_orchestrator(parent):
    import cif_pipeline.orchestrator as orch
    orch.search_external_databases = lambda *a, **k: (None, [])
    orch.cache_get = lambda key: None
    orch.cache_put = lambda key, result: False
    orch.resolve_parent_structure = lambda *a, **k: parent.copy()

    def fake_doping(parent_structure, spec, ask_user):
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
    return orch


@patch("cif_pipeline.orchestrator.search_external_databases", new=None)
@patch("cif_pipeline.orchestrator.cache_get", new=None)
@patch("cif_pipeline.orchestrator.cache_put", new=None)
@patch("cif_pipeline.orchestrator.resolve_parent_structure", new=None)
@patch("cif_pipeline.orchestrator.apply_doping_with_validation", new=None)
def test_route_a_all_four():
    parent = Structure.from_spacegroup(
        "Pm-3m", Lattice.cubic(3.9), ["La", "Mn", "O"],
        [[0, 0, 0], [0.5, 0.5, 0.5], [0, 0.5, 0.5]],
    )
    parent.make_supercell([2, 2, 2])          # 8 La sites -> integral ordering
    orch = _patch_orchestrator(parent)
    from cif_pipeline.models import CompoundQuery
    ask = lambda q, options=None: None

    for rep in REPS:
        t0 = time.perf_counter()
        r = orch.run_pipeline(
            CompoundQuery(raw_input="La0.75Sr0.25MnO3"),
            ask_user=ask, max_iterations=0, seed=0,
            disable_db_search=False, representation=rep,
        )
        dt = time.perf_counter() - t0
        assert r.source != "failed", f"{rep}: {r.notes}"
        assert r.representation == rep, (rep, r.representation)
        cfgs = r.enumerated_configs
        assert cfgs and 1 <= len(cfgs) <= 3, (rep, cfgs)
        cifs = [c["cif_string"] for c in cfgs]
        assert cifs[0] == r.cif_string, f"{rep}: cif_string != best config"
        if rep == "vca":
            assert len(cifs) == 1
            assert not Structure.from_str(cifs[0], fmt="cif").is_ordered
            assert r.vca_cif_string, "vca run should carry the pre-sweep average"
        else:
            for cif in cifs:
                assert Structure.from_str(cif, fmt="cif").is_ordered, \
                    f"{rep}: config not ordered"
        steps = [s for s in (r.trace or []) if isinstance(s, dict)]
        assert any(s.get("step") == "S9_representation" for s in steps), \
            [s.get("step") for s in steps]
        assert any(s.get("step") == "S5_cache"
                   and "representation" in str(s) for s in steps), \
            "result cache was not bypassed for the sweep"
        print(f"PASS route A {rep}: {len(cifs)} cfg {dt:.1f}s "
              f"relaxation_skipped={r.relaxation_skipped}", flush=True)


# ---- 3. honest failures -----------------------------------------------------
def test_honest_failures():
    bad = generate_doped_cif(req("no_such_rep"), parent=batio3_parent())
    assert bad.status == "unsupported", bad.status
    assert "no_such_rep" in bad.notes, bad.notes

    no_host = generate_doped_cif(req("sqs", host_site_species=None),
                                 parent=batio3_parent())
    assert no_host.status == "needs_input", no_host.status

    spinel = generate_doped_cif(req("sqs", base_family="spinel"),
                                parent=batio3_parent())
    assert spinel.status == "unsupported", (spinel.status, spinel.notes)
    assert "spinel" in spinel.notes and "technique" in spinel.notes

    # pre-existing pipeline behaviour (a finding, not a flag bug): aliovalent
    # non-spinel doping asks for a charge-compensation decision instead of
    # guessing, so the route-B sweep cannot run without an answer.
    aliovalent = generate_doped_cif(
        DopantRequest(host_formula="CeO2", dopant_element="Sm",
                      dopant_fraction=0.2, host_site_species="Ce",
                      representation="sqs", seed=0),
        parent=ceo2_parent())
    assert aliovalent.status == "needs_input", \
        (aliovalent.status, aliovalent.notes)
    assert "compensation" in ", ".join(
        str(x) for x in ([aliovalent.notes] if isinstance(aliovalent.notes, str)
                         else aliovalent.notes)).lower()
    print("PASS failures: unknown rep -> unsupported; missing host -> "
          "needs_input; spinel -> unsupported; aliovalent Sm:CeO2 -> "
          "needs_input (charge-compensation question, recorded as finding)")


# ---- 4. route A guard: undoped input + representation -----------------------
@patch("cif_pipeline.orchestrator.search_external_databases", new=None)
@patch("cif_pipeline.orchestrator.cache_get", new=None)
@patch("cif_pipeline.orchestrator.cache_put", new=None)
def test_route_a_undoped_guard():
    import cif_pipeline.orchestrator as orch
    from cif_pipeline.models import CompoundQuery
    orch.search_external_databases = lambda *a, **k: (None, [])
    orch.cache_get = lambda key: None
    orch.cache_put = lambda key, result: False
    r = orch.run_pipeline(
        CompoundQuery(raw_input="NaCl"), ask_user=lambda q, options=None: None,
        max_iterations=0, disable_db_search=True, representation="sqs",
    )
    assert r.source == "failed", (r.source, r.notes)
    assert "doped" in r.notes.lower(), r.notes

    # unknown value must fail before any parent lookup, not inside the sweep
    bad = orch.run_pipeline(
        CompoundQuery(raw_input="La0.75Sr0.25MnO3"),
        ask_user=lambda q, options=None: None,
        max_iterations=0, disable_db_search=True,
        representation="no_such_rep",
    )
    assert bad.source == "failed", (bad.source, bad.notes)
    assert "no_such_rep" in bad.notes, bad.notes
    print("PASS route A guard: undoped input -> failed; unknown representation "
          "-> failed before any parent lookup")


if __name__ == "__main__":
    test_route_b_all_four()
    test_route_a_all_four()
    test_honest_failures()
    test_route_a_undoped_guard()
    print("ALL representation FLAG TESTS PASS")
