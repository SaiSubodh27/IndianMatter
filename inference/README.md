# Inference deployment

The inference image runs FastAPI under Gunicorn on Linux. It exposes `POST /health/hi` and authenticated `POST /score`. It shares the platform calculator and account authentication. The application needs the platform MongoDB and the same `SECRET_KEY` as the issuing API. Health checks establish process availability only.

## Layout

| File | Purpose |
|---|---|
| `api.py` | Registers inference routes only. |
| `Dockerfile` | Builds the Linux image and starts Gunicorn. |
| `requirements.txt` | References shared pinned inference dependencies. |
| `download_models.py` | Downloads selected groups into `src/checkpoints`. |
| `src/checkpoints/ioncast` | IonCast v5 ensemble and v6 corrector. |
| `src/checkpoints/crystalformer` | CrystalFramer property checkpoints. |
| `src/data/input` | Private per-account request folders. Successful inputs are deleted; failed and partial requests retain metadata, CIF and error details. |

## Download checkpoints

The [IndianMatter model repository](https://huggingface.co/SaiSubodh/indianmatter-models/tree/dc79b04bc3dbb800d278908cda70d710fdbad30f) inventory was checked at the revision pinned in the downloader. Review licences and provenance before deployment. From the repository root, install the downloader dependency and fetch the default groups.

```sh
python -m pip install huggingface-hub==0.36.0
python inference/download_models.py
```

| Group | Files | Runtime |
|---|---|---|
| IonCast | `v5_base_models.pkl`, `v5_model2_A.pkl`, `v5_meta_model.pkl`, `v5_mlp_models.pkl`, `v5_quantile_transformer.pkl`, `v6_corrector_model.pkl` | Used by the ionic conductivity predictor. |
| CrystalFramer | `mp_e_form.ckpt`, `mp_bandgap.ckpt`, `mp_bulk_modulus.ckpt`, `mp_shear_modulus.ckpt` | Requires the matching upstream CrystalFramer Latticeformer checkout and CUDA runtime. Download alone does not enable inference. |

### Optional checkpoint inventory

The downloader stores files under `inference/src/checkpoints/`. The default download includes IonCast and CrystalFramer. The remaining groups are optional research artifacts and require compatible native runtimes and adapters.

```text
IndianMatter checkpoint downloads
Repository: https://huggingface.co/SaiSubodh/indianmatter-models
Revision: dc79b04bc3dbb800d278908cda70d710fdbad30f

Run from repository root:
  python -m pip install huggingface-hub==0.36.0
  python inference/download_models.py
  python inference/download_models.py --profile chgnet

IONCAST (default)
  src/checkpoints/ioncast/v5_base_models.pkl
  src/checkpoints/ioncast/v5_model2_A.pkl
  src/checkpoints/ioncast/v5_meta_model.pkl
  src/checkpoints/ioncast/v5_mlp_models.pkl
  src/checkpoints/ioncast/v5_quantile_transformer.pkl
  src/checkpoints/ioncast/v6_corrector_model.pkl

CRYSTALFORMER (default)
  src/checkpoints/crystalformer/mp_e_form.ckpt
  src/checkpoints/crystalformer/mp_bandgap.ckpt
  src/checkpoints/crystalformer/mp_bulk_modulus.ckpt
  src/checkpoints/crystalformer/mp_shear_modulus.ckpt

CHGNET (optional research artifact)
  src/checkpoints/chgnet/chgnet_model.pt
  src/checkpoints/chgnet/chgnet_0.3.0_e29f68s314m37.pth.tar

M3GNET (optional research artifact)
  src/checkpoints/m3gnet/model.json
  src/checkpoints/m3gnet/model.pt
  src/checkpoints/m3gnet/state.pt

MACE (optional research artifact)
  src/checkpoints/mace/20231203mace128L1_epoch199model

CRYSTALLM (optional research artifact)
  src/checkpoints/crystallm/crystallm_v1_small/ckpt.pt

CrystalFramer also needs its matching upstream CUDA runtime and checkout.
Optional groups require their own compatible runtimes and adapters.
Only download trusted artifacts. See README.md for deployment details.
```

Use `python inference/download_models.py --profile chgnet` to download a single group, or repeat `--profile` for multiple groups. Use `--profile all` for every group. Only load trusted checkpoints, especially pickle files. CrystalFramer requires its matching upstream Latticeformer checkout and CUDA runtime.

## IonCast v6, v7 and v8 status

The [current Hub revision](https://huggingface.co/SaiSubodh/indianmatter-models/tree/4b4f619551d6072de3baf3caccea5b8c093fa41a) was checked separately from the downloader's older pinned revision.

| Version | Published artifacts | Current deployment |
|---|---|---|
| v6 | Both the legacy `ioncast/v6_corrector_model.pkl` and a different retrained model with `v6_features.json` are on the Hub. | The deployed predictor loads the legacy file from its pinned revision. The newer model and schema are not wired in. |
| v7 | No v7 artifact was found in the current Hub inventory. The local research folder contains `corrector_v7.py` and `v7_out/corrector_v7.joblib`. | No v7 adapter is registered for `/score`. |
| v8 | `v8_ea_model.pkl`, `v8_features.json`, prediction and feature extraction scripts are published under `ioncast_4models/04_model_v8_pure_ml/`. | The deployed downloader and scoring route do not use v8. It predicts minimum migration barriers in eV. Its published script estimates conductivity using a fixed Arrhenius prefactor. |

The v6 model card reports that the original corrector could produce a constant residual, yielding approximately 1.795 × 10^-6 S/cm when added to its static anchor. The newer model has a different SHA-256 and requires its matching feature schema. Its published script defaults missing features to zero, so validate feature coverage before integrating it.

The local v7 report lists leave-one-family-out MAE of 2.612 for the selected ridge model and 2.551 for the mean baseline in log10 conductivity units. This result does not establish improved transfer. The v8 training script uses numeric dataset columns, including properties that may be unavailable from a CIF alone. Verify feature provenance and held-out performance before deployment.

### Download the newer research artifacts

These commands download the published v6 and v8 files into the checkpoint directory without changing the production model selection.

```sh
hf download SaiSubodh/indianmatter-models \
  --revision 4b4f619551d6072de3baf3caccea5b8c093fa41a \
  --local-dir inference/src/checkpoints \
  ioncast_4models/03_model_v6_obliex_corrector/artifacts/v6_corrector_model.pkl \
  ioncast_4models/03_model_v6_obliex_corrector/artifacts/v6_features.json \
  ioncast_4models/03_model_v6_obliex_corrector/predict.py \
  ioncast_4models/04_model_v8_pure_ml/artifacts/v8_ea_model.pkl \
  ioncast_4models/04_model_v8_pure_ml/artifacts/v8_features.json \
  ioncast_4models/04_model_v8_pure_ml/extract_v8_features.py \
  ioncast_4models/04_model_v8_pure_ml/predict.py
```

The pinned downloader still selects the legacy v6 artifact. Before switching versions, validate the matching feature schemas, units, missing-feature behavior and independent benchmark results. Add tested adapters for v7 and v8 before exposing them through scoring.

## Environment variables

Create a local, untracked file named `inference/.env.inference` with the following contents. Fill in the required values using your secret manager. `MONGO_URL` must point to the platform database and `SECRET_KEY` must match the issuing API. Never commit real credentials.

```dotenv
# Save locally as inference/.env.inference and fill in real values.
# Never commit the populated file. Docker Compose reads it through env_file.

# Required for authenticated /score. Use the same database and JWT key as the platform.
MONGO_URL=
MONGO_ACCOUNT_DB_NAME=IndianMaterialsAI
MONGO_DB_NAME=IndianMaterialsAI
SECRET_KEY=

# Optional. Required for Materials Project / energy-above-hull lookups.
MP_API_KEY=

# Optional MongoDB connection timeout in milliseconds.
MONGO_SERVER_SELECTION_TIMEOUT_MS=10000

# Optional shared prediction cache (the inference score route bypasses it).
ENABLE_SHARED_PREDICTION_CACHE=false

# Optional private Hugging Face access token for downloading checkpoints.
# Public downloads do not require this.
HF_TOKEN=

# Container defaults are set in Dockerfile.
# IONCAST_MODELS_DIR=/app/inference/src/checkpoints/ioncast
# CRYSTALFORMER_WEIGHTS_DIR=/app/inference/src/checkpoints/crystalformer
# INFERENCE_INPUT_DIR=/app/inference/src/data/input
# CRYSTALFORMER_REPO_DIR=/path/to/mounted/crystalframer
# CRYSTALFORMER_MODULUS_TRANSFORM=log10
```

## Build and run

From the repository root, download the checkpoints and run

```sh
docker build -f inference/Dockerfile -t indianmatter-inference .
docker run --rm -p 127.0.0.1:5000:5000 --env-file inference/.env.inference \
  --mount type=bind,source="$(pwd)/inference/src/checkpoints",target=/app/inference/src/checkpoints,readonly \
  --mount type=volume,source=indianmatter-inputs,target=/app/inference/src/data/input \
  indianmatter-inference
```

For Docker Compose, save the following as `inference/compose.yml` locally and run `docker compose -f inference/compose.yml up --build -d`. Stop it with `docker compose -f inference/compose.yml down`.

```yaml
services:
  inference:
    build:
      context: ..
      dockerfile: inference/Dockerfile
    ports:
      - "127.0.0.1:5000:5000"
    env_file:
      - .env.inference
    volumes:
      - type: bind
        source: ./src/checkpoints
        target: /app/inference/src/checkpoints
        read_only: true
      - type: volume
        source: inference-inputs
        target: /app/inference/src/data/input
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen(urllib.request.Request('http://localhost:5000/health/hi', method='POST'), timeout=5)"]
      interval: 30s
      timeout: 8s
      start_period: 180s
      retries: 5
    restart: unless-stopped

volumes:
  inference-inputs:
```

To enable native CrystalFramer, provision the matching upstream checkout and compatible CUDA dependencies in a derived image, mount the checkout and set `CRYSTALFORMER_REPO_DIR`. The base image is CPU-oriented. Configure GPU access and verify native outputs before production.

Gunicorn uses one Uvicorn ASGI worker. The full platform Dockerfile also uses Gunicorn on port 8000. Increase worker count only after measuring memory and reviewing background job coordination.

## Verify

```sh
curl -X POST http://localhost:5000/health/hi
curl -X POST http://localhost:5000/score \
  -H "Authorization: Bearer $TOKEN" \
  -F reqId=sample-001 -F file=@sample.cif \
  -F properties=density,volume,num_sites -F temperature=298.15
```

Use a valid account token issued by the platform. The score response contains flat values and per-property statuses. A partial or unavailable result is retained for investigation. Restrict access to the input volume and configure retention and backups. A successful structural calculation does not validate the scientific accuracy of model predictions.


## How Checkpoints Work (Why Not in Git & 3 Setup Options)

The model weights total several hundred MB, and `v5_base_models.pkl` alone is **104.6 MB**, which exceeds GitHub's 100 MB per-file limit without Git LFS. Because of this, `inference/src/checkpoints/` stores `.gitkeep` placeholders in Git, and all **44 checkpoint files** are hosted on Hugging Face at **`https://huggingface.co/SaiSubodh/indianmatter-models`**.

### Exact Path Mapping (`inference/Dockerfile`)
Running `python inference/download_models.py` populates:
```text
inference/src/checkpoints/
├── ioncast/                <- IONCAST_MODELS_DIR (v5_*.pkl, v6_corrector_model.pkl, a_cols.pkl, base_cols.pkl)
├── crystalformer/          <- CRYSTALFORMER_WEIGHTS_DIR (all 9 .ckpt files)
├── chgnet/                 <- chgnet_model.pt
├── m3gnet/                 <- model.json, model.pt, state.pt
├── crystallm/              <- crystallm_v1_small/ckpt.pt
├── prediction/             <- bfsy_pipeline.pkl
└── ioncast_4models/        <- v6 + v8 research artifacts (--profile ioncast_research)
```

### Option 1 — Download Once on Host & Mount Read-Only (Recommended)
```bash
python -m pip install "huggingface-hub>=0.24"
HF_HUB_DISABLE_XET=1 python inference/download_models.py --profile ioncast --profile crystalformer
# or --profile all to include chgnet, m3gnet, crystallm, bfsy, and v8
```
Then mount read-only when starting the container:
```bash
docker run --gpus all -p 5000:5000 \
  --env-file inference/.env.inference \
  -v "$(pwd)/inference/src/checkpoints:/app/inference/src/checkpoints:ro" \
  inference-image
```
Small Docker image, fast rebuilds, no re-downloading on restart, and resilient to Hugging Face downtime.

### Option 2 — Auto-Download on First Container Boot
Run `python inference/download_models.py --profile all` inside a startup entrypoint whenever `inference/src/checkpoints/ioncast/v5_base_models.pkl` is missing, paired with a persistent volume so weights download only once.

### Option 3 — Bake Into Docker Image (Offline Deployments)
Run `python inference/download_models.py --profile ioncast --profile crystalformer` during `docker build` (passing `HF_TOKEN` as a build secret if the repo is private). Produces a larger (1–2+ GB) self-contained image.
