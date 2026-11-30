"""Kaagaz government platform: spec registry, applications, analytics, and mock government APIs.

Runs in Docker Compose (service `govapi`, port 8010); see docs/RUNBOOK.md.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import analytics, applications, registry, studio
from .mocks import edistrictup, namematch, saral
from .seed import seed

load_dotenv()


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed()
    yield


app = FastAPI(
    title="Kaagaz Government Platform (Uttar Pradesh, demo)",
    version="0.1.0",
    description=(
        "Demo backend for Kaagaz. **MOCK** routes mirror real published contracts: API Setu "
        "e-District UP pull (`/edistrictup/v3/*`, `/certificate/v3/edistrictup/*`), SARAL/UMANG "
        "service APIs (`/umang/...`), NIC AI strict-name-match (`/nic/ai/...`). **PROPOSED** routes "
        "(`/services`, `/applications`, `/analytics`) are the platform Kaagaz suggests governments "
        "expose; they do not exist publicly today. All data is fictional."
    ),
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.middleware("http")(studio.gate)

app.include_router(studio.router)
app.include_router(registry.router)
app.include_router(applications.router)
app.include_router(analytics.router)
app.include_router(edistrictup.spec_router)
app.include_router(edistrictup.live_router)
app.include_router(saral.router)
app.include_router(namematch.router)


CONSOLE = Path(__file__).resolve().parent / "static" / "console"


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    """The officer console (static/console/index.html) once it exists; the API docs until then."""
    return RedirectResponse("console/" if (CONSOLE / "index.html").exists() else "docs")


app.mount("/console", StaticFiles(directory=CONSOLE, html=True, check_dir=False), name="console")


@app.get("/health", include_in_schema=False)
def health() -> dict:
    return {"ok": True}


def custom_openapi() -> dict:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
    components = schema.setdefault("components", {})
    real = edistrictup.openapi_components()
    for section in ("schemas", "responses", "securitySchemes"):
        components.setdefault(section, {}).update(real.get(section, {}))
    components["schemas"].update(registry.SPEC_SCHEMA_DEFS)
    components["schemas"]["RuleSpec"] = registry.SPEC_SCHEMA
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi
