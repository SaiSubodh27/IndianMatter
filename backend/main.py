from pathlib import Path
import os
import sys
import secrets
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Depends, HTTPException
from fastapi.responses import JSONResponse
from pymongo.errors import ConnectionFailure
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Compatibility shim for newer ASE versions where ExpCellFilter moved to ase.filters
try:
    import ase.filters
    import ase.constraints
    if not hasattr(ase.constraints, "ExpCellFilter") and hasattr(ase.filters, "ExpCellFilter"):
        ase.constraints.ExpCellFilter = ase.filters.ExpCellFilter
except Exception:
    pass #it is related to atomic coordinates and external unit cell vectors (lattic lengths)

# Ensure backend, cif_generator, and property_prediction_models are in sys.path
BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent

for p in [PROJECT_ROOT, BACKEND_DIR, PROJECT_ROOT / "cif_generator", PROJECT_ROOT / "property_prediction_models"]:
    p_str = str(p)
    if p_str not in sys.path:
        sys.path.insert(0, p_str)

from api.calculator_router import router as calculator_router

from routes import (
    auth_routes,
    user_routes,
    oqmd,
    aflow,
    jarvis,
    database_routes,
    indianmatter,
    cif_routes,
    materials_routes,
    transport_router,
    literature_routes,
)
from model_service import load_models
from auth import get_current_user
from routes.workflow_routes import router as workflow_router, recover_interrupted_jobs
from routes.inference_adapter import router as adapter_router

# CIF Generator pipeline (integrated from the CIF-generator project).
# Exposes POST /cif/api/generate, /cif/api/doped-cif, /cif/api/parse-formula, ...
# and serves its web UI at /cif/.
try:
    from webapp import app as cif_generator_app
    _CIF_APP_AVAILABLE = True
except Exception as _cif_import_error:  # keep main API up even if heavy ML deps are missing
    cif_generator_app = None
    _CIF_APP_AVAILABLE = False
    print(f"[startup] CIF generator disabled: {_cif_import_error}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    recover_interrupted_jobs()
    print("[startup] Loading global ML models...")
    load_models()
    
    mp_key = os.getenv("MP_API_KEY")
    print(f"[startup] MP_API_KEY {'present' if mp_key else 'MISSING — MP endpoints will return 500'}")
    
    for provider, available in auth_routes.configured_providers().items():
        if not available:
            print(f"[startup] {provider} sign-in disabled. Configure {provider.upper()} OAuth credentials to enable it.")

    yield
    print("[shutdown] Cleaning up resources...")


app = FastAPI(
    title="Indian Materials AI Backend",
    description="Authentication, User Management, and Property Prediction Platform",
    lifespan=lifespan,
    docs_url=None if os.getenv("PRODUCTION") == "1" else "/docs",
    redoc_url=None if os.getenv("PRODUCTION") == "1" else "/redoc",
    openapi_url=None if os.getenv("PRODUCTION") == "1" else "/openapi.json",
)


@app.exception_handler(ConnectionFailure)
async def database_offline(_request: Request, _error: ConnectionFailure):
    # PyMongo opens connections lazily and can lose a connection after startup.
    return JSONResponse(status_code=503, content={"detail": "Database unavailable. Please try again later."})


# CORS Middleware Setup
app.add_middleware(
    CORSMiddleware,
    allow_origins=[v.strip() for v in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if v.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Session Middleware for OAuth state
session_secret = os.getenv("SESSION_SECRET") or secrets.token_urlsafe(48)
app.add_middleware(
    SessionMiddleware,
    secret_key=session_secret
)

# Core & Authentication Routes
app.include_router(adapter_router)
app.include_router(workflow_router, prefix="/api/workflows", tags=["Workflows"])
app.include_router(auth_routes.router, prefix="/api/auth", tags=["Auth"])
app.include_router(user_routes.router, prefix="/api/users", tags=["Users"])

# Prediction & Inference Pipeline Routes
app.include_router(cif_routes.router, prefix="/api/cif", tags=["CIF Generator & Analyzer"])

# External Databases & Internal Datasets
app.include_router(materials_routes.router, prefix="/api/materials", tags=["Materials Project"])
app.include_router(oqmd.router, prefix="/api/oqmd", tags=["OQMD"])
app.include_router(aflow.router, prefix="/api/aflow", tags=["AFLOW"])
app.include_router(jarvis.router, prefix="/api/jarvis", tags=["JARVIS"])
app.include_router(database_routes.router, prefix="/api/dataset", tags=["Dataset"])
app.include_router(indianmatter.router, prefix="/api/indianmatter", tags=["IndianMatter DB"])
app.include_router(literature_routes.router, prefix="/api/literature", tags=["Literature"])

# ---------------------------------------------------------
# CALCULATIONS ROUTER
# ---------------------------------------------------------
app.include_router(calculator_router, dependencies=[Depends(get_current_user)])
app.include_router(transport_router.router, prefix="/api/calculations", dependencies=[Depends(get_current_user)])

@app.middleware("http")
async def protect_cif_inference(request: Request, call_next):
    if request.method == "POST" and request.url.path.rstrip("/") in {
        "/cif/api/generate", "/cif/api/doped-cif", "/cif/api/batch-process",
        "/cif/api/resolve-disambiguation",
    }:
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            return JSONResponse(status_code=401, content={"detail": "Sign in required."})
        try:
            await get_current_user(header[7:])
        except HTTPException as error:
            return JSONResponse(status_code=error.status_code, content={"detail": error.detail})
    if request.url.path.rstrip("/") == "/cif/api/auth/login":
        return JSONResponse(status_code=410, content={"detail": "Use /api/auth/login."})
    return await call_next(request)


# Mount the integrated CIF generator app (UI at /cif/, API at /cif/api/...)
if _CIF_APP_AVAILABLE:
    if os.getenv("PRODUCTION") == "1":
        cif_generator_app.router.routes[:] = [
            route for route in cif_generator_app.router.routes
            if getattr(route, "path", "") not in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json")
        ]
    app.mount("/cif", cif_generator_app)


@app.get("/")
def read_root():
    return {
        "status": "online",
        "message": "Welcome to the IndianMaterialsAI Internal API",
        **({"documentation": app.docs_url} if app.docs_url else {})
    }
