"""FastAPI application for ARKS API."""

import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import chat, documents, mindmaps
from app.api.schemas import HealthResponse

logger = logging.getLogger(__name__)

app = FastAPI(
    title="ARKS API",
    description="Adaptive Reasoning Knowledge System API",
    version="0.1.0",
)

# CORS middleware for Streamlit client
ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:8501",  # Streamlit default
    "http://127.0.0.1:8501",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)


# Debug: Print config on startup
@app.on_event("startup")
async def startup_event():
    """Print startup diagnostics."""
    from app.api.deps import get_arks_config

    config = get_arks_config()
    logger.info(f"{'=' * 60}")
    logger.info("[STARTUP] ARKS API Configuration Loaded:")
    logger.info(f"  Router Model: {config.router_model.model_name}")
    logger.info(f"  Executor Model: {config.executor_model.model_name}")
    logger.info(f"  Evaluator Model: {config.evaluator_model.model_name}")
    logger.info(f"{'=' * 60}")


# Include routers
app.include_router(chat.router, prefix="/api")
app.include_router(documents.router, prefix="/api")
app.include_router(mindmaps.router, prefix="/api")


@app.get("/api/health", response_model=HealthResponse, tags=["health"])
async def health_check():
    """Health check endpoint."""
    return HealthResponse(status="healthy", version="0.1.0")


@app.get("/", tags=["root"])
async def root():
    """Root endpoint with API info."""
    return {
        "name": "ARKS API",
        "version": "0.1.0",
        "docs": "/docs",
        "health": "/api/health",
    }
