# Models, configuration and deployment

## Runtime inventory

| Component | Purpose | Configuration and current status |
| --- | --- | --- |
| CrystalFormer service | Formation energy, band gap, bulk and shear modulus | Checkpoints in `property_prediction_models/CrystalFormer/weights`. Set `CRYSTALFORMER_REPO_DIR` to the compatible source directory containing models, dataloaders and params. Local test used heuristics because the source was unavailable. |
| CrystaLLM | Generate CIF candidates when retrieval fails | Install the crystallm package and set `CRYSTALLM_CHECKPOINT_PATH` to the checkpoint directory containing ckpt.pt. Verify the tokenizer and checkpoint match. Generation without a usable checkpoint may fail. |
| IonCast v5 and v6 | Activation energy and ionic conductivity | Local joblib models in `property_prediction_models/pretrained_models`. The v6 corrector is optional. Features are lithium-specific. The log A model may be constant. Results outside the training domain require validation. |
| MACE-MP-0 | Geometry relaxation | Set `MACE_MODEL` and `MACE_DEVICE`. Install mace-torch and provision the matching checkpoint. Relaxation is optional and its status is recorded. |
| CHGNet | Optional atomistic potential and offline feature extraction | Install chgnet and provision its supported weights. Verify the specific route actually invokes it before claiming a prediction. |
| MatGL / M3GNet | Optional graph potential and offline features | Install a compatible matgl runtime and its matching weights. No successful native inference was established in this run. |
| Derived properties | Elastic quantities derived from bulk and shear moduli | Analytical formulas in `property_prediction_models/CrystalFormer/derived_properties.py`. They inherit upstream uncertainty. |
| E_hull service | Stability lookup or approximation | `property_prediction_models/prediction/EHull_Prediction_Tool`. Reference selection and calculation method matter. Review the returned source and validate against a matching phase diagram. |
| Structure analysis | Sites, density and volume | pymatgen computes these directly from the supplied CIF. Cell choice affects site count and volume. |

The repository contains additional research and training artifacts. Their presence does not establish a production inference route. No enzyme prediction model is registered. Unsupported properties return an unavailable status with a reason.

## Model sources

The local property checkpoints use [CrystalFramer](https://github.com/omron-sinicx/crystalframer), specifically the Latticeformer implementation. The similarly named [CrystalFormer](https://github.com/deepmodeling/CrystalFormer) is a different model. The local CPU test could not load the angle-projection weights with the upstream CPU encoder. Provision the upstream CUDA implementation and validate outputs before deployment. The local checkout is pinned to commit 0921650c64d462ddfc969491354bd0f5215ef856. The temporary CPU import experiment was unable to reproduce the trained architecture. [CrystaLLM](https://github.com/lantunes/CrystaLLM) publishes its original checkpoints through Zenodo. [CHGNet](https://github.com/CederGroupHub/chgnet) documents its pretrained potentials. No Hugging Face model ID or revision is configured for these native adapters. The separate [CrystaLLM-pi](https://github.com/C-Bone-UCL/CrystaLLM-pi) project provides Hugging Face models with a different interface. Substituting one requires a tested adapter and pinned revision. Do not treat a Hub model name as a compatible checkpoint.

## Storage and authentication

The default account collection is `IndianMaterialsAI.users` on `MONGO_URL`. Existing accounts remain accessible through `MONGO_ACCOUNT_DB_NAME`. New jobs, saved results and DFT requests use `IndianMatter.generation_jobs`, `IndianMatter.user_saved_results` and `IndianMatter.dft_requests` through `MONGO_DB_NAME`. Each record is scoped to the signed-in account ID. Shared prediction-cache synchronization is disabled by default. The database is managed by MongoDB, so there is no fixed local file path in the application. Find the physical data path using the MongoDB server configuration or its `storage.dbPath`. Back up the database before changing names.

The browser stores the bearer token in sessionStorage or localStorage according to the sign-in choice. Password hashes are stored in the account collection. Google and GitHub buttons are enabled only when both provider credentials are configured. Configure the provider callback URLs and stable `SECRET_KEY` and `SESSION_SECRET` values for deployment. No Google credentials were present in the local environment.

The sample inference adapter saves inputs under `INFERENCE_INPUT_DIR/<account-id>/<reqId>-<uuid>-input.json` and a corresponding structure CIF. Set a private persistent volume and a retention policy. The score response is flat and requires authentication.

## DFT requests

Set `DFT_REQUEST_EMAIL` to the review recipient, `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM` and, where required, `SMTP_USER` and `SMTP_PASSWORD`. The sender must be authorized by the SMTP provider. Gmail may require an approved app password or an organization SMTP relay. No Gmail account authorization can be created from an email address alone. Requests remain stored with pending_configuration when SMTP is missing. Failed delivery is recorded. This workflow does not run VASP or Quantum ESPRESSO.

## Compatibility with sample-project

The [sample README](https://github.com/drugparadigm/sample-project) describes a Dockerized multipart inference API. IndianMatter exposes `POST /health/hi` and authenticated `POST /score`. Send `reqId`, `file` (CIF), optional `properties` and `temperature` as multipart form fields. Supply the account bearer token in the Authorization header.

The adapter calls the existing property service and returns flat values with per-property statuses. Successful requests delete their temporary input directory. Failed, partial and estimated requests retain the CIF, input metadata and `error.json` under the private `INFERENCE_INPUT_DIR` account directory. Request IDs are validated and a unique suffix prevents collisions. Configure retention and access controls for this directory.

The Docker Compose setup mounts local IonCast checkpoints read-only. Native model runtimes and additional checkpoints must be provisioned separately. The service uses FastAPI, Gunicorn and Python 3.11. See [inference deployment](../inference/README.md) for the image and pinned checkpoint inventory. No pretrained models are downloaded at request time by this adapter. Validate the complete container and consumer authentication in the deployment environment.

## Deployment plan

1. Build a Linux Python 3.11 environment with pinned, tested dependencies. Separate inference dependencies from training packages. Provision licensed model weights and pin source revisions and checksums.
2. Configure MongoDB with authentication, TLS, backups and the two database names. Mount private input storage and model volumes. Store all secrets in the deployment secret manager.
3. Configure stable JWT and session secrets, HTTPS OAuth callback URLs, frontend origin and SMTP credentials. Set PRODUCTION=1 to disable public API documentation. Browser network requests remain observable. Authentication protects inference endpoints.
4. Run one API process for the current in-process executor. Jobs survive browser navigation. On server restart unfinished jobs are marked failed for resubmission. For multiple replicas or automatic recovery, move jobs to a durable queue and separate workers with leases, retries and idempotency.
5. Build the Vite frontend with the public API URL. Deploy behind HTTPS and configure SPA routing, CORS, request limits and rate limits. Serve the 3D viewer dependency locally for restricted networks.
6. Run tests and held-out CIF benchmarks. Verify each native checkpoint, reference provenance, model uncertainty and SMTP delivery before exposing production inference. Add monitoring, retention and access controls.

## CrystalFramer runtime setup

Clone the upstream CrystalFramer repository at the commit above into a private model directory. Set `CRYSTALFORMER_REPO_DIR` to that directory. Install PyTorch, torch-geometric, the matching torch-scatter wheel, CuPy and pytorch-pfn-extras for the target CUDA environment. Follow the upstream Docker instructions for CUDA compatibility. The local Windows CPU has no CUDA device and cannot run these checkpoints faithfully. Verify a non-fallback prediction for each checkpoint against known reference outputs.

## Container and notifications

The root Dockerfile builds a CPU API image using requirements-inference.txt. The image excludes secrets and local model data. Mount trusted model artifacts and the CrystalFramer checkout at runtime. Install the matching GPU dependencies in a CUDA-based image for native CrystalFramer inference. The Docker build was not verified in this environment because Docker is unavailable.

Set MONGO_URL to a reachable MongoDB service, configure secrets through the container runtime, and mount a private volume for INFERENCE_INPUT_DIR. Use one API worker. Desktop notifications require browser permission and an open application tab. In-app activity remains available after navigation. Background browser push when the app is closed requires a service worker and a push service.
