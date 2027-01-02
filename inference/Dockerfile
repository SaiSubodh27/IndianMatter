FROM python:3.11-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PRODUCTION=1 \
    HF_HUB_DISABLE_XET=1 \
    PYTHONPATH=/app/src:/app/src/backend:/app/src/cif_generator:/app/src/property_prediction_models:/app/src/property_prediction_models/CrystalFormer \
    IONCAST_MODELS_DIR=/app/src/checkpoints/ioncast \
    CRYSTALFORMER_WEIGHTS_DIR=/app/src/checkpoints/crystalformer \
    INFERENCE_INPUT_DIR=/app/src/data/input \
    MP_CACHE_DIR=/app/src/property_prediction_models/prediction/EHull_Prediction_Tool/mp_cache

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN chmod +x /app/additional-softwares.sh || true

EXPOSE 5000

CMD ["gunicorn", "api:app", "--worker-class", "uvicorn_worker.UvicornWorker", "--bind", "0.0.0.0:5000", "--workers", "1", "--timeout", "300", "--access-logfile", "-"]
