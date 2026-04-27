import asyncio
import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.middleware import setup_middleware
from app.api.routes import router
from app.api.settings_routes import router as settings_router
from app.config import settings
from app.database import close_db, init_db
from app.scheduler.engine import scheduler
from app.worker.monitor import health_monitor
from app.worker.poller import task_poller

# Configure logging
logging.basicConfig(
    level=getattr(logging, settings.gateway.log_level.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifecycle: startup and shutdown."""
    # Startup
    logger.info("Starting Video Gateway...")
    await init_db()
    scheduler.initialize()

    # Start background workers
    poller_task = asyncio.create_task(task_poller.start())
    monitor_task = asyncio.create_task(health_monitor.start())

    logger.info(f"Video Gateway started on {settings.gateway.host}:{settings.gateway.port}")

    yield

    # Shutdown
    logger.info("Shutting down Video Gateway...")
    await task_poller.stop()
    await health_monitor.stop()
    poller_task.cancel()
    monitor_task.cancel()
    await close_db()
    logger.info("Video Gateway stopped")


app = FastAPI(
    title="Video Gateway",
    description="Unified REST API Gateway for Video/Image Generation Services",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Middleware
setup_middleware(app)

# Routes
app.include_router(router)
app.include_router(settings_router)

# Static files for media
import os as _os
media_path = _os.path.abspath(settings.media.storage_path)
_os.makedirs(media_path, exist_ok=True)
app.mount("/media", StaticFiles(directory=media_path), name="media")

# Static files for frontend
import os as _os_for_static
_frontend_path = _os_for_static.path.join(_os_for_static.path.dirname(__file__), "static")
app.mount("/", StaticFiles(directory=_frontend_path, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.gateway.host,
        port=settings.gateway.port,
        reload=settings.gateway.debug,
        log_level=settings.gateway.log_level.lower(),
    )
