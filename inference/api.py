"""Inference-only ASGI application. Authentication uses the platform account database."""
from fastapi import FastAPI
from routes.inference_adapter import router

app = FastAPI(title="IndianMatter Inference", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router)
