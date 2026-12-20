from fastapi import FastAPI

from app.api.v1.router import api_router
from app.core.config import get_settings

settings = get_settings()

app = FastAPI(
    title=f"{settings.app_name} API",
    version="0.1.0",
    description="Simulated payment processing and fraud detection platform.",
)

app.include_router(api_router, prefix="/api/v1")
