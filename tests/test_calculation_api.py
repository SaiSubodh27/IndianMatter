"""Offline prediction route regressions. Use real CIF parsing and isolate persistence and model I/O."""
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pymatgen.core import Lattice, Structure


@pytest.fixture
def api(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "backend"))
    monkeypatch.setenv("MONGO_URL", "invalid://offline")
    from api import calculator_router as calc
    import materials_db_service as store

    monkeypatch.setattr(calc, "MATERIALS_DB_ENABLED", False)
    monkeypatch.setattr(calc, "CRYSTALFORMER_LOADED", False)
    monkeypatch.setattr(calc, "IONIC_LOADED", False)
    monkeypatch.setattr(calc, "BATCH_JOBS", {})
    app = FastAPI()
    app.include_router(calc.router)
    return TestClient(app), calc, store


@pytest.fixture
def cif():
    return Structure(Lattice.cubic(4), ["Li"], [[0, 0, 0]]).to(fmt="cif")


def predict(client, text, keys, **options):
    return client.post("/api/calculations/predict-properties",
                       files={"file": ("input.cif", text)},
                       data={"properties": keys, **options})


def test_bad_inputs_keep_client_error_status(api, cif):
    client, _, _ = api
    assert predict(client, "bad data", "density").status_code == 422
    assert predict(client, cif, " , ").status_code == 400
    assert predict(client, cif, "density", temperature=0).status_code == 422
    disordered = Structure(Lattice.cubic(4), [{"Li": 0.5, "Na": 0.5}], [[0, 0, 0]])
    response = predict(client, disordered.to(fmt="cif"), "bulk_modulus")
    assert response.status_code == 422
    assert "ordered_output" in response.json()["detail"]["message"]


def test_unavailable_values_are_not_reported_as_calculations(api, cif, monkeypatch):
    client, calc, _ = api
    monkeypatch.setattr(calc, "CRYSTALFORMER_LOADED", True)
    service = Mock()
    service.predict.return_value = {"status": "success", "core_properties": {"band_gap_eV": float("nan")}}
    monkeypatch.setattr(calc, "crystalformer_service", service)
    result = predict(client, cif, "potential_energy,elastic_anisotropy,band_gap,density").json()
    assert result["base_outputs"]["energy_per_atom"]["value"] is None
    assert result["properties"]["density"]["value"] > 0
    for key in ("potential_energy", "elastic_anisotropy", "band_gap"):
        assert result["properties"][key]["status"] == "unavailable"
        assert result["properties"][key]["value"] is None


def test_ionic_alias_uses_energy_and_reuses_inference(api, cif, monkeypatch):
    client, calc, _ = api
    monkeypatch.setattr(calc, "IONIC_LOADED", True)
    predict_transport = Mock(return_value={
        "status": "calculated", "conductivity_s_cm": 0.003, "activation_energy_ev": 0.4,
    })
    monkeypatch.setattr(calc, "calculate_ionic_transport_for_structure", predict_transport)
    result = predict(client, cif, "ionic_conductivity,ionic_conductivity_activation_energy").json()
    values = result["properties"]
    assert values["ionic_conductivity"]["value"] == 0.003
    assert values["ionic_conductivity_activation_energy"]["value"] == 0.4
    assert values["ionic_conductivity_activation_energy"]["unit"] == "eV"
    predict_transport.assert_called_once()


def test_structure_temperature_and_property_selection_control_reuse(api, cif, monkeypatch):
    client, calc, store = api
    documents = []

    def find_one(query, **kwargs):
        return next((dict(doc) for doc in documents if all(doc.get(k) == v for k, v in query.items())), None)

    def upsert(query, update, **kwargs):
        doc = find_one(query) or {"_id": len(documents)}
        doc.update(update["$set"])
        documents.append(doc)
        return {"_id": doc["_id"]}

    collection = SimpleNamespace(find_one=find_one, find_one_and_update=upsert)
    monkeypatch.setattr(store, "predictions_collection", collection)
    monkeypatch.setattr(calc, "MATERIALS_DB_ENABLED", True)
    first = predict(client, cif, "volume,density").json()
    assert not first.get("cached_from_db")
    assert predict(client, cif, "density,volume").json()["cached_from_db"]
    assert not predict(client, cif, "volume,density", temperature=400).json().get("cached_from_db")
    assert not predict(client, cif, "volume").json().get("cached_from_db")
    other = Structure(Lattice.cubic(5), ["Li"], [[0, 0, 0]]).to(fmt="cif")
    changed = predict(client, other, "volume,density").json()
    assert changed["properties"]["volume"]["value"] == pytest.approx(125)
    assert len(documents) == 4
    assert store.compute_cif_hash("1 23") != store.compute_cif_hash("12 3")


def test_batch_duplicate_archive_entries_and_failures(api, cif):
    client, _, _ = api
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("same.cif", cif)
        with pytest.warns(UserWarning, match="Duplicate"):
            archive.writestr("same.cif", "not a crystal")
    url = "/api/calculations/batch-predict"
    res = client.post(url, files={"files": ("batch.zip", stream.getvalue())},
                      data={"properties": "density,bulk_modulus"})
    assert res.status_code == 200, res.text
    job = res.json()["job_id"]
    results = client.get(f"{url}/results/{job}").json()
    assert results["status"] == "completed"
    assert results["summary"] == {"total": 2, "successful": 0, "warnings": 1, "failed": 1}
    assert client.get(f"{url}/download/{job}").status_code == 200


def test_zip_limits_are_checked_before_starting_job(api, monkeypatch):
    client, calc, _ = api
    monkeypatch.setattr(calc, "MAX_CIF_BYTES", 8)
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("large.cif", b"x" * 9)
    res = client.post("/api/calculations/batch-predict", files={"files": ("a.zip", stream.getvalue())})
    assert res.status_code == 413
    assert not calc.BATCH_JOBS


def test_transport_cleans_up_after_prediction_failure(api, cif, monkeypatch):
    from routes import transport_router as transport

    paths = []

    def fail(path, temperature):
        paths.append(Path(path))
        assert paths[-1].read_bytes() == cif.encode()
        raise ValueError("prediction failed")

    monkeypatch.setattr(transport, "MODELS_LOADED", True)
    monkeypatch.setattr(transport, "predict_conductivity_from_path", fail)
    app = FastAPI()
    app.include_router(transport.router)
    with pytest.raises(ValueError, match="prediction failed"):
        TestClient(app).post("/ionic-conductivity", files={"file": ("same.CIF", cif)})
    assert paths and not paths[0].exists()


def test_fallback_values_are_labelled_and_not_reused(api, cif, monkeypatch):
    client, calc, _ = api
    service = Mock()
    service.predict.return_value = {
        "status": "success",
        "is_fallback": True,
        "model_source": "test surrogate",
        "core_properties": {"band_gap_eV": 1.5},
    }
    monkeypatch.setattr(calc, "CRYSTALFORMER_LOADED", True)
    monkeypatch.setattr(calc, "crystalformer_service", service)
    monkeypatch.setattr(calc, "MATERIALS_DB_ENABLED", True)
    save = Mock()
    monkeypatch.setattr(calc, "save_material_prediction", save)
    response = predict(client, cif, "band_gap", bypass_cache=True)
    assert response.status_code == 200
    prop = response.json()["properties"]["band_gap"]
    assert prop["status"] == "estimated"
    assert prop["source_model"] == "test surrogate"
    save.assert_not_called()


def test_missing_model_does_not_break_other_routes(api, monkeypatch):
    client, calc, _ = api
    url = "/api/calculations/crystalformer/predict"
    assert client.post(url).status_code == 400
    assert client.post(url, data={"formula": "NaCl"}).status_code == 503
    assert client.get("/api/calculations/batch-properties").status_code == 200


def test_sample_cifs_roundtrip_through_batch(api):
    client, _, _ = api
    samples = client.get("/api/calculations/batch-sample-cifs").json()["samples"]
    assert len(samples) == 2
    response = client.post(
        "/api/calculations/batch-predict",
        files=[("files", (item["filename"], item["content"])) for item in samples],
        data={"properties": "formula,density,volume"},
    )
    job = response.json()["job_id"]
    results = client.get(f"/api/calculations/batch-predict/results/{job}").json()
    assert results["summary"]["successful"] == 2
    assert {row["formula"] for row in results["results"]} == {"NaCl", "Si"}


def test_batch_keeps_rows_and_explains_csv_failure(api, monkeypatch):
    client, calc, _ = api
    monkeypatch.setattr(calc, "generate_csv_string", Mock(side_effect=ValueError("invalid export")))
    response = client.post("/api/calculations/batch-predict", files={"files": ("a.cif", "bad data")})
    job = response.json()["job_id"]
    status = client.get(f"/api/calculations/batch-predict/status/{job}").json()
    assert status["status"] == "failed"
    assert "CSV" in status["error"]
    assert client.get(f"/api/calculations/batch-predict/download/{job}").status_code == 409


def test_real_crystalformer_fallback_does_not_invent_formation_energy(api, cif, monkeypatch):
    client, calc, _ = api
    service = calc.crystalformer_service
    assert service is not None
    monkeypatch.setattr(service, "repo_dir", None)
    monkeypatch.setattr(service, "ehull_service", None)
    monkeypatch.setattr(calc, "CRYSTALFORMER_LOADED", True)
    response = predict(client, cif, "formation_energy,bulk_modulus")
    assert response.status_code == 200, response.text
    properties = response.json()["properties"]
    assert properties["formation_energy"]["value"] is None
    assert properties["formation_energy"]["status"] == "unavailable"
    assert properties["bulk_modulus"]["status"] == "estimated"


def test_zero_band_gap_and_false_stability_are_valid_results(api, cif, monkeypatch):
    client, calc, _ = api
    service = Mock()
    service.predict.return_value = {
        "status": "success",
        "core_properties": {"band_gap_eV": 0.0},
        "stability": {"is_stable": False},
    }
    monkeypatch.setattr(calc, "CRYSTALFORMER_LOADED", True)
    monkeypatch.setattr(calc, "crystalformer_service", service)
    result = predict(client, cif, "band_gap,is_stable,band_gap_eV").json()["properties"]
    assert result["band_gap"]["value"] == result["band_gap_eV"]["value"] == 0.0
    assert result["is_stable"]["value"] is False
    assert all(prop["status"] == "calculated" for prop in result.values())
    service.predict.assert_called_once()
