"""Authenticated, persisted workflow jobs and DFT requests."""
import logging
import os
import smtplib
import ssl
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.message import EmailMessage
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import get_current_user
from database import db

router = APIRouter()
log = logging.getLogger(__name__)
executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="cif-job")


def now():
    return datetime.now(timezone.utc)


def collection(name):
    if db is None:
        raise HTTPException(503, "Workflow storage unavailable.")
    return db[name]


def public(doc):
    result = {k: v for k, v in doc.items() if k not in ("_id", "owner", "request")}
    if isinstance(result.get("details"), dict):
        result["details"] = {k: v for k, v in result["details"].items() if k != "cif_content"}
    return result


class GenerationInput(BaseModel):
    formula: str = Field(min_length=1, max_length=200)
    space_group: str | None = None
    is_doped_hint: bool | None = None
    host_formula: str | None = None
    dopant_element: str | None = None
    host_site_species: str | None = None
    dopant_fraction: float | None = Field(default=None, gt=0, le=1)
    co_dopants: list[dict] = Field(default_factory=list, max_length=8)


def run_job(job_id, payload):
    jobs = collection("generation_jobs")
    try:
        from webapp import GenerationRequest, generate_cif, _json_safe
        from cif_pipeline.trace import trace_listener
        jobs.update_one({"_id": job_id}, {"$set": {"status": "running", "started_at": now()}})

        def record(step):
            jobs.update_one({"_id": job_id}, {"$push": {"steps": _json_safe(step)}, "$set": {"updated_at": now()}})

        token = trace_listener.set(record)
        try:
            result = generate_cif(GenerationRequest(**payload))
        finally:
            trace_listener.reset(token)
        result = _json_safe(result)
        ok = bool(result.get("success") and result.get("cif_string"))
        jobs.update_one({"_id": job_id}, {"$set": {
            "status": "completed" if ok else "failed", "result": result,
            "error": None if ok else (result.get("notes") or "No valid structure was produced."),
            "finished_at": now(), "updated_at": now(), "read": False,
        }})
    except Exception:
        log.exception("CIF job %s failed", job_id)
        jobs.update_one({"_id": job_id}, {"$set": {
            "status": "failed", "error": "Generation failed. Review the recorded steps and server logs.",
            "finished_at": now(), "updated_at": now(), "read": False,
        }})


@router.post("/generation", status_code=202)
def start_generation(payload: GenerationInput, user=Depends(get_current_user)):
    job_id = str(uuid4())
    data = payload.model_dump()
    doc = {"_id": job_id, "id": job_id, "owner": user["_id"], "kind": "cif",
           "formula": payload.formula, "request": data, "status": "queued",
           "steps": [], "read": True, "created_at": now(), "updated_at": now()}
    collection("generation_jobs").insert_one(doc)
    executor.submit(run_job, job_id, data)
    return public(doc)


class PredictionInput(BaseModel):
    filename: str = Field(max_length=200)
    cif: str = Field(default="", max_length=2_000_000)
    formula: str = Field(default="", max_length=200)
    properties: list[str] = Field(min_length=1, max_length=60)
    temperature: float = Field(default=298.15, gt=0, le=10000, allow_inf_nan=False)


def run_prediction(job_id, data):
    import asyncio
    import io
    from starlette.datastructures import UploadFile
    jobs = collection("generation_jobs")
    try:
        from api.calculator_router import predict_properties
        jobs.update_one({"_id": job_id}, {"$set": {"status": "running", "started_at": now(),
            "steps": [{"step": "Prediction", "status": "ok", "message": "Structure submitted to property engines."}]}})
        if not data["cif"]:
            from webapp import GenerationRequest, generate_cif
            from cif_pipeline.trace import trace_listener
            from webapp import _json_safe
            def record(step):
                jobs.update_one({"_id": job_id}, {"$push": {"steps": _json_safe(step)}, "$set": {"updated_at": now()}})
            token = trace_listener.set(record)
            try:
                generated = generate_cif(GenerationRequest(formula=data["formula"]))
            finally:
                trace_listener.reset(token)
            if not generated.get("success") or not generated.get("cif_string"):
                raise ValueError("CIF generation failed")
            data["cif"] = generated["cif_string"]
        upload = UploadFile(io.BytesIO(data["cif"].encode()), filename=data["filename"])
        result = asyncio.run(predict_properties(file=upload, properties=",".join(data["properties"]),
            temperature=data["temperature"], bypass_cache=True))
        jobs.update_one({"_id": job_id}, {"$set": {"status": "completed", "result": {**result, "cif_string": data["cif"]},
            "finished_at": now(), "updated_at": now(), "read": False},
            "$push": {"steps": {"step": "Prediction", "status": "ok", "message": "Review each property status and warnings."}}})
    except Exception:
        log.exception("Prediction job %s failed", job_id)
        jobs.update_one({"_id": job_id}, {"$set": {"status": "failed",
            "error": "Prediction failed. Check CIF validity and model availability.",
            "finished_at": now(), "updated_at": now(), "read": False}})


@router.post("/prediction", status_code=202)
def start_prediction(payload: PredictionInput, user=Depends(get_current_user)):
    if not payload.filename.lower().endswith(".cif") or not (payload.cif or payload.formula.strip()):
        raise HTTPException(422, "Provide a CIF filename and CIF content or a formula.")
    job_id = str(uuid4())
    data = payload.model_dump()
    doc = {"_id": job_id, "id": job_id, "owner": user["_id"], "kind": "prediction",
           "formula": payload.formula or payload.filename, "request": data, "status": "queued",
           "steps": [], "read": True, "created_at": now(), "updated_at": now()}
    collection("generation_jobs").insert_one(doc)
    executor.submit(run_prediction, job_id, data)
    return public(doc)


@router.get("/generation")
def list_generation(user=Depends(get_current_user)):
    docs = collection("generation_jobs").find({"owner": user["_id"]}).sort("created_at", -1).limit(100)
    return [public(doc) for doc in docs]


@router.get("/generation/{job_id}")
def get_generation(job_id: str, user=Depends(get_current_user)):
    doc = collection("generation_jobs").find_one({"_id": job_id, "owner": user["_id"]})
    if not doc:
        raise HTTPException(404, "Job not found.")
    return public(doc)


@router.post("/generation/{job_id}/read")
def read_generation(job_id: str, user=Depends(get_current_user)):
    result = collection("generation_jobs").update_one(
        {"_id": job_id, "owner": user["_id"]}, {"$set": {"read": True}})
    if not result.matched_count:
        raise HTTPException(404, "Job not found.")
    return {"ok": True}


class DFTInput(BaseModel):
    formula: str = Field(min_length=1, max_length=200)
    functional: str = Field(default="PBE", max_length=30)
    cutoff_ev: float = Field(default=520, gt=0, le=10000)
    kpoints: str = Field(default="4x4x4", max_length=30)
    notes: str = Field(default="", max_length=3000)
    cif_filename: str = Field(default="", max_length=255)
    cif_content: str = Field(default="", max_length=2_000_000)


def send_dft_request(request_id):
    requests = collection("dft_requests")
    doc = requests.find_one({"_id": request_id})
    if not doc:
        return
    host = os.getenv("SMTP_HOST")
    sender = os.getenv("SMTP_FROM_EMAIL") or os.getenv("SMTP_FROM")
    username = os.getenv("SMTP_USERNAME") or os.getenv("SMTP_USER")
    password = os.getenv("SMTP_PASSWORD")
    recipient = os.getenv("DFT_REQUEST_EMAIL") or sender
    if not all((host, sender, recipient)):
        requests.update_one({"_id": request_id}, {"$set": {"delivery": "pending_configuration"}})
        return
    try:
        details = doc.get("details", {})
        cif_content = details.get("cif_content") or ""
        cif_filename = (details.get("cif_filename") or "").strip()
        if cif_filename:
            cif_filename = os.path.basename(cif_filename)
            if not cif_filename.lower().endswith(".cif"):
                cif_filename += ".cif"
        elif cif_content:
            safe_formula = "".join(c for c in details.get("formula", "structure") if c.isalnum() or c in "-_") or "structure"
            cif_filename = f"{safe_formula}.cif"

        msg = EmailMessage()
        msg["Subject"] = f"IndianMatter DFT Request: {details.get('formula', '')} ({request_id[:8]})"
        msg["From"] = f"IndianMatter Platform <{sender}>"
        msg["To"] = recipient
        if doc.get("email"):
            msg["Reply-To"] = doc["email"]

        body_lines = [
            "New DFT Validation Request submitted on IndianMatter",
            "-" * 52,
            f"Request ID   : {request_id}",
            f"Requester    : {doc.get('user_name') or 'Researcher'} <{doc.get('email', '')}>",
            f"Organization : {doc.get('organization') or 'Not specified'}",
            f"Formula / ID : {details.get('formula', '')}",
            f"Functional   : {details.get('functional', '')}",
            f"Cutoff (eV)  : {details.get('cutoff_ev', '')}",
            f"k-point mesh : {details.get('kpoints', '')}",
            f"Attached CIF : {cif_filename if cif_content else 'None'}",
            "",
            "Additional Notes:",
            details.get("notes") or "(none)",
        ]
        msg.set_content("\n".join(body_lines))

        if cif_content:
            msg.add_attachment(
                cif_content.encode("utf-8"),
                maintype="chemical",
                subtype="x-cif",
                filename=cif_filename,
            )

        with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=20) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if username and password:
                smtp.login(username, password)
            smtp.send_message(msg)
        requests.update_one({"_id": request_id}, {"$set": {"delivery": "sent"}})
    except Exception:
        log.exception("DFT email delivery failed for %s", request_id)
        requests.update_one({"_id": request_id}, {"$set": {"delivery": "failed"}})


@router.post("/dft", status_code=202)
def request_dft(payload: DFTInput, tasks: BackgroundTasks, user=Depends(get_current_user)):
    filename, content = payload.cif_filename, payload.cif_content
    if bool(filename) != bool(content):
        raise HTTPException(422, "Provide both CIF filename and content.")
    if filename and (filename.replace(chr(92), "/").split("/")[-1] != filename or
                     not filename.lower().endswith(".cif") or
                     len(content.encode("utf-8")) > 2_000_000 or
                     not any(line.lstrip().lower().startswith("data_") for line in content.splitlines())):
        raise HTTPException(422, "Provide a valid CIF file up to 2 MB.")
    request_id = str(uuid4())
    details = payload.model_dump()
    collection("dft_requests").insert_one({
        "_id": request_id,
        "owner": user["_id"],
        "email": user["email"],
        "user_name": user.get("name"),
        "organization": user.get("organization"),
        "details": details,
        "created_at": now(),
        "delivery": "queued",
    })
    tasks.add_task(send_dft_request, request_id)
    return {"id": request_id, "status": "requested", "message": "Request stored and queued for email delivery to the IndianMatter team."}


@router.get("/dft")
def list_dft(user=Depends(get_current_user)):
    return [public(doc) for doc in collection("dft_requests").find(
        {"owner": user["_id"]}).sort("created_at", -1).limit(50)]

class SavedResultInput(BaseModel):
    formula: str = Field(min_length=1, max_length=200)
    result: dict


@router.post("/saved", status_code=201)
def save_result(payload: SavedResultInput, user=Depends(get_current_user)):
    import json
    if len(json.dumps(payload.result, allow_nan=False).encode()) > 2_000_000:
        raise HTTPException(413, "Result is too large.")
    record_id = str(uuid4())
    collection("user_saved_results").insert_one({
        "_id": record_id,
        "id": record_id,
        "owner": user["_id"],
        "owner_email": user.get("email"),
        "owner_name": user.get("name"),
        "owner_organization": user.get("organization"),
        "owner_role": user.get("role", "researcher"),
        "formula": payload.formula,
        "result": payload.result,
        "created_at": now(),
    })
    return {"id": record_id}


@router.get("/saved")
def saved_results(user=Depends(get_current_user)):
    return [public(doc) for doc in collection("user_saved_results").find(
        {"owner": user["_id"]}).sort("created_at", -1).limit(100)]


@router.delete("/saved/{record_id}")
def delete_saved(record_id: str, user=Depends(get_current_user)):
    res = collection("user_saved_results").delete_one({"_id": record_id, "owner": user["_id"]})
    if not res.deleted_count:
        raise HTTPException(404, "Saved result not found.")
    return {"ok": True}

def recover_interrupted_jobs():
    """Single-worker deployment recovery. Never silently leave jobs running after restart."""
    try:
        collection("generation_jobs").update_many(
            {"status": {"$in": ["queued", "running"]}},
            {"$set": {"status": "failed", "read": False, "updated_at": now(),
                      "finished_at": now(), "error": "Server restarted before completion. Submit the job again."}})
    except Exception:
        log.warning("Could not recover interrupted workflow jobs.", exc_info=True)
