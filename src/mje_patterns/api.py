"""Application setup: create the app, attach routers and error handlers."""
from contextlib import asynccontextmanager
import logging

from fastapi.concurrency import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from mje_patterns.routers import analyses, jobs, webhooks
from mje_patterns.config import get_settings
from mje_patterns.routers import intake



logger = logging.getLogger(__name__)

def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("Starting mje-patterns with settings: %s", settings.safe_summary())
    yield  # the app runs here

app = FastAPI(title="MJE Patterns API", version="0.2.0", lifespan=lifespan)
app.include_router(analyses.router, prefix="/v1")
app.include_router(jobs.router, prefix="/v1")
app.include_router(webhooks.router, prefix="/v1")
app.include_router(intake.router, prefix="/v1")

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# ---------- One error format for every failure ----------
def error_body(code: str, message: str, details: list | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or []}}


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    details = [
        {"field": ".".join(str(p) for p in err["loc"][1:]), "message": err["msg"]}
        for err in exc.errors()
    ]
    return JSONResponse(status_code=422,
                        content=error_body("validation_error", "Request is invalid", details))


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code,
                        content=error_body(f"http_{exc.status_code}", str(exc.detail)))


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500,
                        content=error_body("internal_error", "Unexpected server error"))