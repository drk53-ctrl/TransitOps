import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.database import Base, engine, ensure_schema_columns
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


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "TransitOps"}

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
