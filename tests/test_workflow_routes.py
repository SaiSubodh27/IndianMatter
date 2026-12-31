import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "cif_generator"))

from routes import workflow_routes as workflows
from cif_pipeline.trace import Trace, trace_listener


def test_trace_listener_is_scoped():
    records = []
    token = trace_listener.set(records.append)
    try:
        trace = Trace()
        trace.record("S1_input_guard", "ok")
    finally:
        trace_listener.reset(token)
    trace.record("S2_recognition", "ok")
    assert [r["step"] for r in records] == ["S1_input_guard"]


def test_generation_is_owned_and_queued(monkeypatch):
    collection = MagicMock()
    executor = MagicMock()
    monkeypatch.setattr(workflows, "collection", lambda _: collection)
    monkeypatch.setattr(workflows, "executor", executor)
    result = workflows.start_generation(workflows.GenerationInput(formula="NaCl"), {"_id": "owner"})
    assert result["status"] == "queued"
    assert "owner" not in result and "request" not in result
    assert collection.insert_one.call_args.args[0]["owner"] == "owner"
    executor.submit.assert_called_once()


def test_other_user_cannot_read_job(monkeypatch):
    collection = MagicMock()
    collection.find_one.return_value = None
    monkeypatch.setattr(workflows, "collection", lambda _: collection)
    with pytest.raises(HTTPException) as exc:
        workflows.get_generation("job", {"_id": "other"})
    assert exc.value.status_code == 404
    collection.find_one.assert_called_once_with({"_id": "job", "owner": "other"})


def test_prediction_requires_structure_or_formula():
    with pytest.raises(HTTPException) as exc:
        workflows.start_prediction(workflows.PredictionInput(filename="test.cif", properties=["density"]), {"_id": "u"})
    assert exc.value.status_code == 422


def test_dft_email_requires_configuration(monkeypatch):
    collection = MagicMock()
    collection.find_one.return_value = {"email": "test@example.com", "details": {"formula": "NaCl"}}
    monkeypatch.setattr(workflows, "collection", lambda _: collection)
    for name in ("SMTP_HOST", "SMTP_FROM", "DFT_REQUEST_EMAIL"):
        monkeypatch.delenv(name, raising=False)
    workflows.send_dft_request("id")
    assert collection.update_one.call_args.args[1]["$set"]["delivery"] == "pending_configuration"
