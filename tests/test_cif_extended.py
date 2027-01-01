import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from pymatgen.core import Structure, Lattice

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cif_generator"))
from cif_pipeline.models import DopingSpec
from cif_pipeline.joint_search import joint_candidates
from cif_pipeline.optimade import structure_from_entry, search_provider
from cif_pipeline.diffcsp import integer_formula, generate_diffcsp
from cif_pipeline.chgnet_relax import relax_chgnet


def test_joint_two_orbits_exact_and_spectators():
    st = Structure(Lattice.orthorhombic(5, 6, 7),
        [{"Mg": .5, "Ni": .5}, {"Al": .75, "Ga": .25}, "O"],
        [[0,0,0],[.3,.4,.2],[.5,.5,.5]])
    spec = DopingSpec("MgAlO","Mg","Ni",.5, co_dopants=[DopingSpec("MgAlO","Al","Ga",.25)])
    candidates, info = joint_candidates(st,spec,budget=4)
    assert info["multiplier"] == 4
    assert info["coverage"] == "sampled"
    assert all(s.is_ordered and len(s) == 12 for s in candidates)
    for s in candidates:
        assert s.composition.get_el_amt_dict() == {"Mg":2,"Ni":2,"Al":3,"Ga":1,"O":4}
    assert joint_candidates(st,spec,seed=5,budget=4)[1]["scores"] == joint_candidates(st,spec,seed=5,budget=4)[1]["scores"]


def test_joint_same_site_three_species_and_limits():
    st = Structure(Lattice.cubic(4), [{"Fe":.5,"Ti":.25,"Cr":.25},"O"], [[0,0,0],[.5,.5,.5]])
    spec = DopingSpec("FeO","Fe","Ti",.25,co_dopants=[DopingSpec("FeO","Fe","Cr",.25)])
    out, info = joint_candidates(st,spec)
    assert info["multiplier"] == 4
    assert out[0].composition.get_el_amt_dict() == {"Fe":2,"Ti":1,"Cr":1,"O":4}
    with pytest.raises(ValueError, match="limits"):
        joint_candidates(st,spec,max_atoms=3)


def entry():
    return {"id":"a","attributes":{"lattice_vectors":[[4,0,0],[0,4,0],[0,0,4]],
        "cartesian_site_positions":[[0,0,0],[2,2,2]],"species_at_sites":["Na","Cl"],
        "species":[{"name":"Na","chemical_symbols":["Na"],"concentration":[1]},
                   {"name":"Cl","chemical_symbols":["Cl"],"concentration":[1]}],
        "dimension_types":[1,1,1]}}


class Session:
    def __init__(self, pages): self.pages, self.calls = iter(pages), []
    def get(self, url, **kw):
        self.calls.append((url,kw))
        value = next(self.pages)
        return SimpleNamespace(status_code=value[0],json=lambda:value[1])


def test_optimade_pagination_and_wrong_composition():
    wrong = entry(); wrong["attributes"]["species"][0]["chemical_symbols"] = ["K"]
    session = Session([(200,{"data":[wrong],"links":{"next":"?page=2"}}),
                       (200,{"data":[entry()],"links":{}})])
    hits, result = search_provider("https://example.org/v1","NaCl",session=session)
    assert len(hits) == 1 and result["rejected"] == 1 and result["complete"]
    assert len(session.calls) == 2
    assert not session.calls[0][1]["allow_redirects"]
    assert session.calls[0][1]["params"]["filter"] == 'chemical_formula_reduced = "ClNa"'


@pytest.mark.parametrize("status,expected",[(401,"ACCESS_RESTRICTED"),(403,"ACCESS_RESTRICTED"),(500,"UNAVAILABLE")])
def test_optimade_errors(status,expected):
    _, result = search_provider("https://example.org/v1","NaCl",session=Session([(status,{})]))
    assert result["status"] == expected


def test_optimade_cross_origin_and_invalid_sites():
    hits, result = search_provider("https://example.org/v1","NaCl",
        session=Session([(200,{"data":[],"links":{"next":"https://other.example/data"}})]))
    assert not hits and not result["complete"]
    bad = entry(); bad["attributes"]["dimension_types"] = [1,1,0]
    with pytest.raises(ValueError): structure_from_entry(bad)


def test_diffcsp_exact_formula_and_unconfigured(monkeypatch):
    assert integer_formula("Na0.5Cl0.5") in ("NaCl","ClNa")
    with pytest.raises(ValueError): integer_formula("Mg0.67Ni0.33O")
    for k in ("DIFFCSP_REPO_DIR","DIFFCSP_MODEL_PATH","DIFFCSP_PYTHON"): monkeypatch.delenv(k,raising=False)
    assert generate_diffcsp("NaCl")[1]["status"] == "unavailable"


def test_diffcsp_subprocess_contract(tmp_path,monkeypatch):
    (tmp_path/"scripts").mkdir()
    (tmp_path/"scripts"/"sample.py").write_text("# test")
    model = tmp_path/"model"; model.mkdir()
    monkeypatch.setenv("DIFFCSP_REPO_DIR",str(tmp_path))
    monkeypatch.setenv("DIFFCSP_MODEL_PATH",str(model))
    monkeypatch.setenv("DIFFCSP_PYTHON","python")
    st = Structure(Lattice.cubic(4),["Na","Cl"],[[0,0,0],[.5,.5,.5]])
    def run(cmd,**kwargs):
        folder = Path(cmd[cmd.index("--save_path")+1])/cmd[cmd.index("--formula")+1]
        folder.mkdir()
        (folder/"candidate.cif").write_text(st.to(fmt="cif"))
        return SimpleNamespace(returncode=0)
    with patch("cif_pipeline.diffcsp.subprocess.run",side_effect=run):
        outputs, info = generate_diffcsp("NaCl")
    assert len(outputs) == 1 and info["status"] == "generated"


def test_chgnet_skips_disorder_and_disabled(monkeypatch):
    monkeypatch.setenv("CHGNET_ENABLED","1")
    st = Structure(Lattice.cubic(4),[{"Mg":.5,"Ni":.5},"O"],[[0,0,0],[.5,.5,.5]])
    assert relax_chgnet(st)["status"] == "not_applicable"
    monkeypatch.setenv("CHGNET_ENABLED","0")
    assert relax_chgnet(st)["status"] == "disabled"


def test_main_pipeline_joint_and_chgnet(monkeypatch):
    from cif_pipeline import orchestrator
    from cif_pipeline.models import CompoundQuery
    monkeypatch.setenv("LLM_RECOGNITION","off")
    parent = Structure(Lattice.orthorhombic(5,6,7), ["Mg","Al","O"],
                       [[0,0,0],[.3,.4,.2],[.5,.5,.5]])
    spec = DopingSpec("MgAlO","Mg","Ni",.5,
                      co_dopants=[DopingSpec("MgAlO","Al","Ga",.25)])
    monkeypatch.setattr(orchestrator,"classify_compound",lambda *a,**k:(True,spec))
    monkeypatch.setattr(orchestrator,"resolve_parent_structure",lambda *a,**k:parent)
    seen = []
    def compare(st):
        seen.append(st.copy())
        return {"status":"converged","energy_eV":-10,"max_force_eV_A":0,"cif":st.to(fmt="cif")}
    monkeypatch.setattr("cif_pipeline.chgnet_relax.relax_chgnet",compare)
    monkeypatch.setattr(orchestrator,"relax_with_mace",lambda s,*a,**k: SimpleNamespace(
        structure=s, converged=True, relaxation_skipped=True, max_force=0.0, energy=None))
    result = orchestrator.run_pipeline(CompoundQuery(raw_input="Mg0.5Ni0.5Al0.75Ga0.25O"),
                                       disable_db_search=True,seed=2)
    assert result.cif_string, result.notes
    assert seen and seen[0].is_ordered
    assert result.evidence["chgnet"]["status"] == "converged"
    assert result.evidence["search"]["method"] in ("enumeration","seeded_joint_sqs")


def test_registry_discovery_allowlist(monkeypatch):
    from cif_pipeline import optimade
    monkeypatch.setenv("OPTIMADE_ENABLED","1")
    monkeypatch.setenv("OPTIMADE_DISCOVER_IDS","aflow,untrusted")
    optimade._DISCOVERY_CACHE.clear()
    class Registry:
        def get(self, *args, **kwargs):
            return SimpleNamespace(raise_for_status=lambda:None, json=lambda:{"data":[
                {"attributes":{"link_type":"child","base_url":"https://aflow.org/API/optimade/"}},
                {"attributes":{"link_type":"child","base_url":"https://evil.example/"}}]})
    urls, outcomes = optimade.discover_providers(Registry())
    assert urls == ("https://aflow.org/API/optimade/v1",)
    assert outcomes[-1]["status"] == "ACCESS_RESTRICTED"
    optimade._DISCOVERY_CACHE.clear()


def test_diffcsp_timeout_and_wrong_formula(tmp_path,monkeypatch):
    import subprocess
    (tmp_path/"scripts").mkdir()
    (tmp_path/"scripts"/"sample.py").write_text("# stub")
    model = tmp_path/"model"; model.mkdir()
    for k,v in {"DIFFCSP_REPO_DIR":tmp_path,"DIFFCSP_MODEL_PATH":model,"DIFFCSP_PYTHON":"python"}.items():
        monkeypatch.setenv(k,str(v))
    with patch("cif_pipeline.diffcsp.subprocess.run",side_effect=subprocess.TimeoutExpired("python",1)):
        outputs, status = generate_diffcsp("NaCl")
    assert not outputs and status["status"] == "unavailable"
    def run(cmd,**kw):
        folder = Path(cmd[cmd.index("--save_path")+1])/cmd[cmd.index("--formula")+1]
        folder.mkdir()
        wrong = Structure(Lattice.cubic(4),["Mg","O"],[[0,0,0],[.5,.5,.5]])
        (folder/"wrong.cif").write_text(wrong.to(fmt="cif"))
        return SimpleNamespace(returncode=0)
    with patch("cif_pipeline.diffcsp.subprocess.run",side_effect=run):
        outputs, status = generate_diffcsp("NaCl")
    assert not outputs and status["status"] == "no_valid_candidates"


def test_native_chgnet_when_requested(monkeypatch):
    import os
    if os.getenv("RUN_NATIVE_MODEL_TESTS") != "1":
        pytest.skip("native model smoke test is opt-in")
    monkeypatch.setenv("CHGNET_ENABLED","1")
    monkeypatch.setenv("CHGNET_DEVICE","cpu")
    import torch
    torch.set_num_threads(1)
    st = Structure(Lattice.cubic(5.64),["Na","Cl"],[[0,0,0],[.5,.5,.5]])
    result = relax_chgnet(st,steps=50)
    assert result["status"] == "converged", result
    assert result["cif"] and result["max_force_eV_A"] <= .05


def test_native_diffcsp_when_requested():
    import os
    if os.getenv("RUN_NATIVE_MODEL_TESTS") != "1":
        pytest.skip("native DiffCSP smoke test is opt-in")
    if not all(os.getenv(k) for k in ("DIFFCSP_REPO_DIR","DIFFCSP_PYTHON","DIFFCSP_MODEL_PATH")):
        pytest.skip("DiffCSP runtime not configured")
    outputs, result = generate_diffcsp("NaCl", n=1)
    assert outputs and result["status"] == "generated", result


def test_generation_uses_converged_chgnet_when_mace_skipped(monkeypatch):
    from cif_pipeline import generate
    from cif_pipeline.relax import RelaxResult
    st = Structure(Lattice.cubic(5.64),["Na","Cl"],[[0,0,0],[.5,.5,.5]])
    failures = {k:[] for k in ("parse","bond_length","symmetry","charge_balance","duplicate")}
    monkeypatch.setattr(generate,"_call_crystallm",lambda *a,**k:["sample"])
    monkeypatch.setattr(generate,"filter_candidates",lambda *a,**k:([st],failures))
    monkeypatch.setattr(generate,"batch_relax",lambda *a,**k:[RelaxResult(st,0,True,0,relaxation_skipped=True)])
    monkeypatch.setattr("cif_pipeline.chgnet_relax.relax_chgnet",lambda s: {
        "status":"converged","cif":s.to(fmt="cif"),"energy_eV":-7,"max_force_eV_A":0})
    result = generate.generate_with_feedback_loop("NaCl",max_iterations=1)
    assert result.cif_string and result.evidence["relaxation_model"] == "CHGNet"
