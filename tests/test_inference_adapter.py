import sys
from pathlib import Path
import json
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from routes import inference_adapter as adapter


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("INFERENCE_INPUT_DIR", str(tmp_path))
    app = FastAPI()
    app.include_router(adapter.router)
    app.dependency_overrides[adapter.get_current_user] = lambda: {"_id": "test-user"}
    return TestClient(app)


def submit(client, req_id="example"):
    return client.post("/score", data={"reqId": req_id, "properties": "density"},
                       files={"file": ("sample.cif", b"data_sample", "chemical/x-cif")})


def test_success_removes_inputs(client, tmp_path, monkeypatch):
    async def predict(**kwargs):
        assert kwargs["current_user"]["_id"] == "test-user"
        assert kwargs["bypass_cache"] is True
        return {"status": "success", "properties": {"density": {"value": 2.5, "status": "calculated"}}}
    monkeypatch.setattr(adapter, "predict_properties", predict)
    response = submit(client)
    assert response.status_code == 200
    assert response.json()["density"] == 2.5
    assert not list(tmp_path.rglob("structure.cif"))


def test_failure_retains_input_and_reason(client, tmp_path, monkeypatch):
    async def predict(**kwargs):
        raise HTTPException(422, "Invalid structure")
    monkeypatch.setattr(adapter, "predict_properties", predict)
    assert submit(client).status_code == 422
    assert len(list(tmp_path.rglob("structure.cif"))) == 1
    error = next(tmp_path.rglob("error.json"))
    assert "Invalid structure" in json.loads(error.read_text())["error"]


def test_partial_retains_input(client, tmp_path, monkeypatch):
    async def predict(**kwargs):
        return {"status": "success", "properties": {"density": {"value": None, "status": "unavailable"}}}
    monkeypatch.setattr(adapter, "predict_properties", predict)
    assert submit(client).json()["status"] == "error"
    assert len(list(tmp_path.rglob("error.json"))) == 1


def test_path_traversal_rejected(client, tmp_path):
    assert submit(client, "../escape").status_code == 422
    assert not list(tmp_path.rglob("structure.cif"))
