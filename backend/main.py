import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.config import get_smtp_settings
from backend.database import Base, SessionLocal, engine, ensure_schema_columns
from backend.routes import (
    auth_routes,
    dashboard,
    drivers,
    expenses,
    fuel,
    maintenance,
    reports,
    trips,
    users,
    vehicles,
    web,
)

Base.metadata.create_all(bind=engine)
ensure_schema_columns()

app = FastAPI(title="TransitOps")


def _normalize_origin(raw: str) -> str:
    val = raw.strip().rstrip("/")
    if val == "*":
        return "*"
    parsed = urlsplit(val)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return val


raw_origins = os.environ.get("ALLOWED_ORIGINS", "*")
allowed_origins = [_normalize_origin(o) for o in raw_origins.split(",") if o.strip()]
if not allowed_origins:
    allowed_origins = ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=(allowed_origins != ["*"]),
    allow_methods=["*"],
    allow_headers=["*"],
)


class SecurityHeadersMiddleware:
    """Pure ASGI middleware to inject standard security response headers."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing = {k.lower() for k, _ in headers}
                for key, val in (
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                ):
                    if key not in existing:
                        headers.append((key, val))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(SecurityHeadersMiddleware)


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "TransitOps"}


@app.get("/api/health/details")
def health_details():
    db_status = "ok"
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"
    finally:
        db.close()

    provider = os.environ.get("OTP_EMAIL_PROVIDER", "smtp").strip().lower() or "smtp"
    if provider == "resend":
        email_configured = bool(
            os.environ.get("RESEND_API_KEY", "").strip()
            and os.environ.get("RESEND_FROM_EMAIL", "").strip()
        )
    elif provider == "smtp":
        smtp_cfg = get_smtp_settings()
        email_configured = bool(smtp_cfg["username"] and smtp_cfg["password"])
    else:
        email_configured = False

    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "service": "TransitOps",
        "database": db_status,
        "email_provider": provider,
        "email_configured": email_configured,
    }

BASE_DIR = Path(__file__).resolve().parent.parent

app.mount(
    "/static",
    StaticFiles(directory=str(BASE_DIR / "frontend" / "static")),
    name="static",
)

templates = Jinja2Templates(directory=str(BASE_DIR / "frontend" / "templates"))

app.include_router(auth_routes.router)
app.include_router(users.router)
app.include_router(vehicles.router)
app.include_router(drivers.router)
app.include_router(trips.router)
app.include_router(maintenance.router)
app.include_router(fuel.router)
app.include_router(expenses.router)
app.include_router(dashboard.router)
app.include_router(reports.router)
app.include_router(web.router)


@app.exception_handler(StarletteHTTPException)
async def custom_http_exception_handler(request: Request, exc: StarletteHTTPException):
    if request.url.path.startswith("/api") or request.url.path.startswith("/auth/token"):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    if exc.status_code == 404:
        return templates.TemplateResponse(
            request=request,
            name="404.html",
            context={},
            status_code=404,
        )
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    if request.url.path.startswith("/api"):
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})
    return templates.TemplateResponse(
        request=request,
        name="500.html",
        context={},
        status_code=500,
    )
