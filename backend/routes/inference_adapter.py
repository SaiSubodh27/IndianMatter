"""Authenticated multipart inference adapter for the sample-project contract."""
import json
import os
import re
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from auth import get_current_user
from api.calculator_router import predict_properties

router = APIRouter()


@router.post("/health/hi")
def health_hi():
    return {"status": "ok"}


@router.post("/score")
async def score(reqId: str = Form(...), file: UploadFile = File(...),
                properties: str = Form("density,volume,num_sites"),
                temperature: float = Form(298.15), user=Depends(get_current_user)):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", reqId):
        raise HTTPException(422, "Invalid reqId.")
    if not file.filename or not file.filename.lower().endswith(".cif"):
        raise HTTPException(415, "A CIF file is required.")
    if not 0 < temperature <= 10000:
        raise HTTPException(422, "Invalid temperature.")
    data = await file.read(5_000_001)
    if len(data) > 5_000_000:
        raise HTTPException(413, "CIF exceeds 5 MB.")
    # A server-generated suffix prevents duplicate request IDs overwriting inputs.
    root = Path(os.getenv("INFERENCE_INPUT_DIR", "private_data/inference_inputs"))
    folder = root / user["_id"]
    folder.mkdir(parents=True, exist_ok=True)
    prefix = reqId + "-" + str(uuid4())
    with (folder / (prefix + "-input.json")).open("x", encoding="utf-8") as handle:
        json.dump({"reqId": reqId, "properties": properties, "temperature": temperature}, handle)
    with (folder / (prefix + "-structure.cif")).open("xb") as handle:
        handle.write(data)
    await file.seek(0)
    result = await predict_properties(file=file, properties=properties, temperature=temperature, bypass_cache=True)
    flat = {"reqId": reqId, "status": result["status"]}
    for key, prop in result.get("properties", {}).items():
        flat[key] = prop.get("value")
        flat[key + "_status"] = prop.get("status")
        if prop.get("warnings"):
            flat[key + "_warnings"] = str(prop["warnings"])
    return flat
