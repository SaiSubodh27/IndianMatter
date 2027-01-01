# Inference deployment

The inference image runs FastAPI under Gunicorn on Linux. It exposes `POST /health/hi` and authenticated `POST /score`. It shares the platform calculator and account authentication. The application needs the platform MongoDB and the same `SECRET_KEY` as the issuing API. Health checks establish process availability only.

## Layout

| File | Purpose |
|---|---|
| `api.py` | Registers inference routes only. |
| `Dockerfile` | Builds the Linux image and starts Gunicorn. |
| `requirements.txt` | References shared pinned inference dependencies. |
| `model-downloads.txt` | Human-readable checkpoint download checklist. |
| `environment.example.txt` | Environment variable template. Copy to `.env.inference` locally. |
| `compose.yml` | Docker Compose build, ports, environment file and volumes. |
| `model_manifest.json` | Hugging Face repository, revision and checkpoint groups. |
| `download_models.py` | Downloads selected groups into `src/checkpoints`. |
| `src/checkpoints/ioncast` | IonCast v5 ensemble and v6 corrector. |
| `src/checkpoints/crystalformer` | CrystalFramer property checkpoints. |
| `src/data/input` | Private per-account request folders. Successful inputs are deleted; failed and partial requests retain metadata, CIF and error details. |

## Download checkpoints

The [IndianMatter model repository](https://huggingface.co/SaiSubodh/indianmatter-models/tree/dc79b04bc3dbb800d278908cda70d710fdbad30f) inventory was checked at the revision pinned in the manifest. Review licences and provenance before deployment. From the repository root, install the downloader dependency and fetch the default groups.

```sh
python -m pip install huggingface-hub==0.36.0
python inference/download_models.py
```

| Group | Files | Runtime |
|---|---|---|
| IonCast | `v5_base_models.pkl`, `v5_model2_A.pkl`, `v5_meta_model.pkl`, `v5_mlp_models.pkl`, `v5_quantile_transformer.pkl`, `v6_corrector_model.pkl` | Used by the ionic conductivity predictor. |
| CrystalFramer | `mp_e_form.ckpt`, `mp_bandgap.ckpt`, `mp_bulk_modulus.ckpt`, `mp_shear_modulus.ckpt` | Requires the matching upstream CrystalFramer Latticeformer checkout and CUDA runtime. Download alone does not enable inference. |

Additional Hub groups can be downloaded with `--profile chgnet`, `--profile m3gnet`, `--profile mace` or `--profile crystallm`. These are optional research artifacts. Their presence does not register a production route or install native runtimes. See the manifest for exact filenames. Use `--profile all` for all listed groups. Only load trusted checkpoints, especially pickle files.

## Configure and run

Copy `inference/environment.example.txt` to `inference/.env.inference` and fill in the required values. Keep the populated file private. `MONGO_URL` must point to the platform database, and `SECRET_KEY` must match the issuing API. Set `MP_API_KEY` for Materials Project lookups. The template lists optional settings and container path defaults.

From the repository root, download the checkpoints as described above, then run

```sh
docker compose -f inference/compose.yml up --build -d
docker compose -f inference/compose.yml logs -f inference
```

The Compose file mounts the downloaded checkpoints read-only and uses a private volume for request retention. Stop the service with `docker compose -f inference/compose.yml down`. The image can also be built directly with `docker build -f inference/Dockerfile -t indianmatter-inference .`.

To enable native CrystalFramer, provision the pinned upstream checkout and compatible CUDA dependencies in a derived image, mount the checkout and set `CRYSTALFORMER_REPO_DIR`. The base image is CPU-oriented. Configure GPU access and verify native outputs before production.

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

