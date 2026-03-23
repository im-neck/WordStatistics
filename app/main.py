from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes.report import router as report_router
from app.core.config import settings
from app.core.limits import ReportProcessingLimiter
from app.core.storage import ensure_temp_dir


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_temp_dir(settings.temp_dir)

    limiter = ReportProcessingLimiter(
        max_workers=settings.processing_workers,
        max_slots=settings.processing_slots,
    )
    app.state.report_limiter = limiter
    app.state.report_temp_dir = settings.temp_dir
    app.state.report_min_free_space_bytes = settings.min_free_space_bytes

    try:
        yield
    finally:
        limiter.shutdown()


app = FastAPI(title="Wordform Report Service", lifespan=lifespan)
app.include_router(report_router)
