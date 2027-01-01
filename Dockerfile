FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PRODUCTION=1 \
    PYTHONPATH=/app/backend:/app/cif_generator:/app/property_prediction_models \
    IONCAST_MODELS_DIR=/models/ioncast
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements-inference.txt .
RUN pip install --no-cache-dir -r requirements-inference.txt catboost==1.2.10 xgboost==3.2.0 lightgbm==4.6.0
COPY backend/ backend/
COPY cif_generator/ cif_generator/
RUN mkdir -p /models/ioncast /app/private_data
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
