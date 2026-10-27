import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.core.config import settings
from app.api.v1.api import api_router
from app.schemas.health import HealthResponse

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Backend API for FindNest - Smart Lost & Found Community Platform",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json"
)

# CORS Configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request, call_next):
    """Applies defensive security headers to all responses."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.get("/", tags=["Root"])
async def root():
    return {
        "message": "Welcome to FindNest Smart Lost & Found API",
        "docs": "/docs",
        "health": "/api/health"
    }


def check_db_status() -> str:
    try:
        from sqlalchemy import text
        from app.db.session import engine
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return "connected"
    except Exception:
        return "disconnected"


# Direct /api/health endpoint with real database status check
@app.get(
    "/api/health",
    response_model=HealthResponse,
    tags=["Health"],
    summary="Health Check",
    description="Returns operational status of the service"
)
async def api_health() -> HealthResponse:
    db_status = check_db_status()
    return HealthResponse(
        status="healthy" if db_status == "connected" else "degraded",
        app_name=settings.PROJECT_NAME,
        version=settings.VERSION,
        database=db_status
    )


# Mount versioned API routes under /api/v1
app.include_router(api_router, prefix=settings.API_V1_STR)

# Auto-initialize database tables and ML models on application startup
@app.on_event("startup")
def on_startup():
    import logging
    _log = logging.getLogger(__name__)

    try:
        from app.db.init_db import init_db
        init_db()
    except Exception as e:
        _log.warning("Startup init_db encountered warning: %s", e)

    # Preload local models only if explicitly requested (PRELOAD_LOCAL_MODELS=1).
    # Otherwise models initialize lazily on the first inference request, allowing
    # Uvicorn to bind immediately to $PORT and pass cloud health checks in < 1 second.
    if os.environ.get("PRELOAD_LOCAL_MODELS", "0") == "1":
        try:
            from app.services.florence2_caption_service import florence2_caption_service
            _log.info("Preloading fine-tuned Florence-2 model at startup...")
            florence2_caption_service.load_model()
        except Exception as e:
            _log.warning("Failed to preload Florence-2 model at startup: %s", e)

        try:
            from app.services.object_localization_service import object_localization_service
            _log.info("Preloading Object Localization model at startup...")
            object_localization_service.load_model()
        except Exception as e:
            _log.warning("Failed to preload Object Localization model at startup: %s", e)


# Ensure static/uploads exists and mount static directory for local uploads
from app.core.config import BACKEND_DIR
static_dir = (BACKEND_DIR / "static").resolve()
uploads_dir = (static_dir / "uploads").resolve()
uploads_dir.mkdir(parents=True, exist_ok=True)
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

