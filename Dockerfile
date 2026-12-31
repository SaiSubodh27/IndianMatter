# CPU API image. Mount model artifacts and the upstream CUDA environment separately.
FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PRODUCTION=1
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements-inference.txt .
RUN pip install --no-cache-dir -r requirements-inference.txt
COPY backend/ backend/
COPY cif_generator/ cif_generator/
RUN mkdir -p /app/private_data
EXPOSE 8000
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
