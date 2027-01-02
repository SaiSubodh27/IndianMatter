# IndianMatter GPU Inference Service (`drugparadigm/sample-project` contract)

Standalone Dockerized inference API exposing:
- **`POST /health/hi`** — liveness check
- **`POST /score`** — `multipart/form-data` inference endpoint

## Directory Layout
- `api.py` — thin Flask/Gunicorn wrapper (input validation, `reqId` cleanup/error logging)
- `src/inference.py` — main inference pipeline entrypoint
- `src/download_checkpoints.py` — fetches checkpoints into `src/checkpoints/`
- `src/checkpoints/` — model weights folder (CrystalFormer, CHGNet, M3GNet, CrystaLLM, IonCast v5/v6/v8, BFSY)
- `src/data/input/` — per-`reqId` scratch directory (auto-deleted on success; retained with `error.log` on file failure, or `{reqId}_log.json` on string failure)
- `environment.yaml` — Python **3.11 strict** inference-only conda env
- `additional-softwares.sh` — PyG/CuPy CUDA wheels + isolated `icet` SQS conda env
- `Dockerfile` & `.dockerignore`

## Pre-trained Models Downloaded
This service uses checkpoints from **`https://huggingface.co/SaiSubodh/indianmatter-models`** (`src/download_checkpoints.py`), plus standard foundation potentials:
- **CrystalFormer** (9 `.ckpt` checkpoints)
- **CHGNet** (`chgnet_model.pt`)
- **M3GNet** (`model.pt`, `state.pt`)
- **CrystaLLM** (`crystallm_v1_small/ckpt.pt`)
- **MACE-MP-0** (auto-downloaded on first run if not cached)
- **IonCast v5 / v6 / v8** (`.pkl` bundles)
- **BFSY surrogate** (`bfsy_pipeline.pkl`)

## Build & Run
```bash
docker build -t indianmatter-inference .
docker run --gpus all -p 5000:5000 -e HF_TOKEN=<token> indianmatter-inference
```

## Testing
```python
import requests

# 1. Health check
r = requests.post("http://localhost:5000/health/hi", headers={"Accept": "application/json", "Content-Type": "application/json", "Content-Length": "0"})
print(r.status_code, r.text)

# 2. Score with formula
r = requests.post("http://localhost:5000/score", data={"reqId": "test-001", "formula": "LiCoO2", "temperature_k": "300"})
print(r.status_code, r.text)

# 3. Score with CIF upload
with open("structure.cif", "rb") as f:
    r = requests.post("http://localhost:5000/score", data={"reqId": "test-002", "temperature_k": "300"}, files={"cif_file": f})
print(r.status_code, r.text)
```
