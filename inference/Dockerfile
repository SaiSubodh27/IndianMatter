FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PRODUCTION=1 \
    PYTHONPATH=/app/backend:/app/cif_generator:/app/property_prediction_models:/app/inference \
    IONCAST_MODELS_DIR=/app/inference/src/checkpoints/ioncast \
    CRYSTALFORMER_WEIGHTS_DIR=/app/inference/src/checkpoints/crystalformer \
    INFERENCE_INPUT_DIR=/app/inference/src/data/input
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements-inference.txt .
COPY inference/requirements.txt inference/requirements.txt
RUN pip install --no-cache-dir -r inference/requirements.txt
COPY backend/ backend/
COPY cif_generator/ cif_generator/
COPY property_prediction_models/__init__.py property_prediction_models/
COPY property_prediction_models/CrystalFormer/*.py property_prediction_models/CrystalFormer/
COPY inference/ inference/
EXPOSE 5000
CMD ["gunicorn", "inference.api:app", "--worker-class", "uvicorn_worker.UvicornWorker", "--bind", "0.0.0.0:5000", "--workers", "1", "--timeout", "300", "--access-logfile", "-"]
