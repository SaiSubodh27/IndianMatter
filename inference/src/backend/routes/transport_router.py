from starlette.concurrency import run_in_threadpool
from tempfile import TemporaryDirectory
from pathlib import Path
from fastapi import APIRouter, HTTPException, UploadFile, File, Form

# Router tag groups it under Calculations when included in calculator_router.pyW
router = APIRouter(tags=["Calculations"])

IONIC_MODELS = None
try:
    try:
        from predict_ionic_conductivity import load_models
    except ImportError:
        from backend.predict_ionic_conductivity import load_models
    IONIC_MODELS = load_models()
    MODELS_LOADED = True
    print("v5 IonCast Ensembles loaded successfully using schema-safe bridge.")
except Exception as e:
    MODELS_LOADED = False
    print(f"WARNING: Could not load v5 models: {e}")

def predict_conductivity_from_path(file_path: str, temperature: float):
    from material_lookup import lookup_from_app
    measured = lookup_from_app(Path(file_path).read_text(encoding="utf-8"), temperature)
    if measured.get("status") == "matched":
        return {**measured, "status": "success", "ea": None}


    try:
        from predict_ionic_conductivity import predict_one, AlignOpts
    except ImportError:
        from backend.predict_ionic_conductivity import predict_one, AlignOpts
        
    opts = AlignOpts(strict=False)
    try:
        pred = predict_one(Path(file_path), temperature, IONIC_MODELS, apply_corrector=True, opts=opts)
    except (ValueError, IndexError) as exc:
        raise HTTPException(422, "Unable to calculate transport for this CIF.") from exc
    
    mat = pred["material"]
    cond = pred["conductivity"]
    m_out = pred["model_outputs"]
    corr = cond.get("corrected") or {}
    
    conductivity = corr.get("corrected_conductivity_S_per_cm")
    if conductivity is None:
        conductivity = cond.get("base_conductivity_S_per_cm")
    if conductivity is None or m_out.get("Ea_eV") is None:
        raise HTTPException(status_code=503, detail="Ionic transport results unavailable.")

    return {
        "status": "success",
        "formula": mat.get("formula", ""),
        "space_group": mat.get("space_group", "Unknown"),
        "volume": float(mat.get("volume_A3", 0.0)),
        "density": float(mat.get("density_g_cm3", 0.0)),
        "ea": float(m_out["Ea_eV"]),
        "conductivity": float(conductivity),
        "temp": float(temperature)
    }

@router.post("/ionic-conductivity")
async def predict_conductivity(
    file: UploadFile = File(...),
    temperature: float = Form(298.15, gt=0, allow_inf_nan=False)
):
    if not file.filename or not file.filename.lower().endswith(".cif"):
        raise HTTPException(status_code=400, detail="Only .cif files are supported.")


    # Give simultaneous uploads independent paths, and close before reopening on Windows.
    with TemporaryDirectory() as folder:
        path = Path(folder) / "structure.cif"
        with path.open("wb") as temp:
            while chunk := await file.read(1024 * 1024):
                temp.write(chunk)
        return await run_in_threadpool(predict_conductivity_from_path, str(path), temperature)
