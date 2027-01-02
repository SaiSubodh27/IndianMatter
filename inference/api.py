"""Standalone inference-only ASGI application (matches drugparadigm/sample-project layout)."""
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SRC = _HERE / "src"
for _p in (
    _SRC,
    _SRC / "backend",
    _SRC / "cif_generator",
    _SRC / "property_prediction_models",
    _SRC / "property_prediction_models" / "CrystalFormer",
):
    _ps = str(_p)
    if _p.exists() and _ps not in sys.path:
        sys.path.insert(0, _ps)

from fastapi import FastAPI
from routes.inference_adapter import router

app = FastAPI(title="IndianMatter Inference", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router)
