"""Authenticated multipart inference with per-request retention and cleanup."""
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from auth import get_current_user
try:
    from api.calculator_router import predict_properties
except ModuleNotFoundError:
    from backend.api.calculator_router import predict_properties

router = APIRouter()
log = logging.getLogger(__name__)


@router.post("/health/hi")
def health_hi():
    return {"status": "ok"}


def record_failure(folder, reason):
    try:
        (folder / "error.json").write_text(
            json.dumps({"error": str(reason)[:1000]}, indent=2), encoding="utf-8")
    except OSError:
        log.exception("Could not record inference failure")


@router.post("/score")
async def score(reqId: str = Form(...), file: UploadFile = File(...),
                properties: str = Form("density,volume,num_sites"),
                temperature: float = Form(298.15), user=Depends(get_current_user)):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", reqId):
        raise HTTPException(422, "reqId must contain 1–80 letters, digits, underscores or hyphens.")
    if not file.filename or not file.filename.lower().endswith(".cif"):
        raise HTTPException(415, "A CIF file is required.")
    if not 0 < temperature <= 10000:
        raise HTTPException(422, "Temperature must be greater than 0 and at most 10000 K.")
    data = await file.read(5_000_001)
    if len(data) > 5_000_000:
        raise HTTPException(413, "CIF exceeds 5 MB.")

    root = Path(os.getenv("INFERENCE_INPUT_DIR", "private_data/inference_inputs"))
    # Isolate account data and avoid using user-controlled path components.
    owner = hashlib.sha256(str(user["_id"]).encode()).hexdigest()
    parent = root / owner
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=reqId + "-", dir=parent))
    try:
        (folder / "input.json").write_text(json.dumps({
            "reqId": reqId, "properties": properties, "temperature": temperature
        }), encoding="utf-8")
        (folder / "structure.cif").write_bytes(data)
        await file.seek(0)
        result = await predict_properties(file=file, properties=properties,
                                          temperature=temperature, bypass_cache=True,
                                          current_user=user)
        props = result.get("properties") or {}
        successful = bool(props) and result.get("status") == "success" and all(
            p.get("value") is not None and p.get("status") in ("calculated", "measured", "stored")
            for p in props.values())
        flat = {"reqId": reqId, "status": result.get("status", "error")}
        for key, prop in props.items():
            flat[key] = prop.get("value")
            flat[key + "_status"] = prop.get("status")
            if prop.get("warnings"):
                flat[key + "_warnings"] = str(prop["warnings"])
        if successful:
            try:
                shutil.rmtree(folder)
            except OSError:
                log.exception("Could not clean up successful inference input")
        else:
            flat["status"] = "partial" if any(p.get("value") is not None for p in props.values()) else "error"
            record_failure(folder, "One or more requested properties were unavailable or estimated.")
        return flat
    except HTTPException as exc:
        record_failure(folder, f"HTTP {exc.status_code}: {exc.detail}")
        raise
    except Exception as exc:
        record_failure(folder, type(exc).__name__ + ": " + str(exc))
        log.exception("Inference failed for request %s", reqId)
        raise HTTPException(500, "Inference failed. Contact support with the request ID.") from exc
