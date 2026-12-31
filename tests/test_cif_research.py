"""Offline reference cases for the research workflow."""
import sys
from pathlib import Path
from fractions import Fraction
from unittest.mock import patch
import pytest
from pymatgen.core import Lattice, Structure, Composition

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cif_generator"))
from cif_pipeline.evidence import ChemicalSpec, charge_evidence, compare_energies
from cif_pipeline.candidate_search import plan_decoration, checked_cif, select_candidate
from cif_pipeline.representation import warren_cowley_deviation, sweep_representations
from cif_pipeline.models import DopingSpec, CompoundQuery, SearchMatch
from cif_pipeline.search_external import query_provider, group_records
from cif_pipeline.recognition import recognize_compound_formula


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("LLM_RECOGNITION", "off")


def mixed(x):
    return Structure(Lattice.cubic(4.3), [{"Mg": 1-float(x), "Ni": float(x)}, "O"],
                     [[0,0,0], [.5,.5,.5]])


def test_exact_and_approximate_requests_are_distinct():
    with pytest.raises(ValueError, match="100"):
        plan_decoration(mixed(.33), "Mg", "Ni")
    work, pool, n, determinant = plan_decoration(mixed(1/3), "Mg", "Ni", requested_fraction="1/3")
    assert (n, determinant, len(pool)) == (1,3,3)
    with pytest.raises(ValueError, match="100000"):
        plan_decoration(mixed(.33333), "Mg", "Ni")


def test_dilute_single_orbit():
    work, pool, n, determinant = plan_decoration(mixed(.05), "Mg", "Ni")
    assert (determinant, len(pool), n) == (20,20,1)


def test_directed_pairs_include_periodic_images():
    st = Structure(Lattice.cubic(4), ["Mg","Ni"], [[0,0,0],[.5,0,0]])
    # The two axial neighbors are both host. The four transverse images are dopant.
    assert warren_cowley_deviation(st,[0,1],[1],2.1) == pytest.approx(1)
    assert warren_cowley_deviation(st,[0,1],[1],4.01) == pytest.approx(2)
    st.make_supercell([2,1,1])
    assert warren_cowley_deviation(st,list(range(4)),[2,3],4.01) == pytest.approx(2)


def test_explicit_modes_preserve_spectators():
    st = mixed(.2)
    st.append("Mg",[.25,.25,.25])
    for method in ("vca","enumeration","sqs"):
        results = sweep_representations(st,"Mg","Ni",method)
        for out, _ in results:
            assert out.composition.fractional_composition.almost_equals(st.composition.fractional_composition)
            assert sum(site.species["Mg"] == 1 for site in out) >= len(out)//3
            if method == "vca":
                assert out[1].is_ordered and out[2].is_ordered


def test_vacancy_average_cannot_be_ordered():
    st=Structure(Lattice.cubic(5),["Na",{"Cl":.75}],[[0,0,0],[.5,.5,.5]])
    assert checked_cif(st, st.composition, require_ordered=False, allow_vacancies=True)
    with pytest.raises(ValueError):
        checked_cif(st, st.composition)


def test_parent_target_is_immutable():
    spec = DopingSpec("MgO","Mg","Ni",.2)
    resolved = ChemicalSpec.resolve("20% Ni on Mg","MgO",spec)
    spec.dopant_fraction = .4
    assert dict(resolved.amounts) == {"Mg":"4/5","Ni":"1/5","O":"1"}


def test_mixed_valence_and_metal():
    assert charge_evidence(Composition("Fe3O4"))["mixed_valence_possible"]
    assert charge_evidence(Composition("Fe"))["status"] == "not_applicable"


def test_incompatible_energies_and_ties():
    records = [dict(comparison_group_id="a", composition="MgO", method="MLIP",
                    checkpoint=model, charge=0, spin=0, reference_set="A", converged=True,
                    candidate_id=i, atom_count=2, energy=e)
               for i,(model,e) in enumerate([("a",-10),("a",-9.99),("b",-100)])]
    groups = compare_energies(records, .01)
    assert [g["unresolved"] for g in groups] == [[0,1],[2]]


def test_database_failures_and_duplicates():
    def timeout():
        raise TimeoutError()
    assert query_provider("MP",timeout)[1]["status"] == "UNAVAILABLE"
    assert query_provider("COD",lambda: [])[1]["status"] == "NO_MATCH"
    st = Structure(Lattice.cubic(5),["Na","Cl"],[[0,0,0],[.5,.5,.5]])
    a,b,c = [SearchMatch("COD",str(i),st.copy()) for i in range(3)]
    c.structure.scale_lattice(st.volume*2)
    assert len(group_records([a,b,c])) == 2
    assert a.extra["equivalent_records"][0]["id"] == "1"


def test_bad_database_hit_is_blocked():
    from cif_pipeline import orchestrator as o
    match = SearchMatch("COD","1",Structure(Lattice.cubic(4),["Mg","O"],[[0,0,0],[.5,.5,.5]]))
    with patch.object(o,"cache_get",return_value=None), patch.object(o,"search_external_databases",
        return_value=(match,[match])), patch.object(o,"cache_put") as save:
        result = o.run_pipeline(CompoundQuery(raw_input="NaCl"))
    assert result.source == "failed" and not result.cif_string
    save.assert_not_called()


@pytest.mark.parametrize("token", ["Co","CO","No","NO","In","IN"])
def test_case_sensitive_formulas(token):
    assert recognize_compound_formula(token, None).resolved_formula == token


@pytest.mark.parametrize("token", ["iron oxide","CeO2-δ"])
def test_unresolved_input(token):
    assert not recognize_compound_formula(token, None).success

def test_conflicting_substitution_formula_rejected():
    spec = DopingSpec("MgO", "Mg", "Ni", .2)
    with pytest.raises(ValueError, match="conflicts"):
        ChemicalSpec.resolve("wrong", "Mg0.5Ni0.5O", spec)


def test_parent_retrieval_checks_composition():
    from cif_pipeline.doping import resolve_parent_structure
    wrong = SearchMatch("COD", "wrong", Structure(Lattice.cubic(4), ["Na","Cl"], [[0,0,0],[.5,.5,.5]]))
    right = SearchMatch("COD", "right", mixed(0.2))
    right.structure = Structure(Lattice.cubic(4), ["Mg","O"], [[0,0,0],[.5,.5,.5]])
    with patch("cif_pipeline.doping.search_external_databases", return_value=(wrong,[wrong,right])):
        result = resolve_parent_structure(DopingSpec("MgO","Mg","Ni",.2), "", None)
    assert result.composition.element_composition == Composition("MgO")
