from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.admin import router as admin_router
from app.analytics import router as analytics_router
from app.booking import router as booking_router
from app.payments import router as payments_router
from app.services import admin_router as admin_services_router
from app.services import public_router as services_router
from app.client import router as client_router
from app.wheel_admin import router as wheel_admin_router
from app.migrations import run_migrations

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_migrations()
    yield


app = FastAPI(
    title="ANDREEVA HAIR LAB API",
    version="0.3.0",
    description="Telegram Mini App and administration API",
    lifespan=lifespan,
)

app.include_router(booking_router)
app.include_router(admin_router)
app.include_router(analytics_router)
app.include_router(payments_router)
app.include_router(services_router)
app.include_router(admin_services_router)
app.include_router(client_router)
app.include_router(wheel_admin_router)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/health")
async def health():
    return {"status": "ok", "service": "andreeva-hair-lab-new"}


@app.get("/api/health")
async def api_health():
    return JSONResponse({"status": "ok"})


@app.get("/")
async def client_app():
    page = STATIC_DIR / "index.html"
    if page.exists():
        return FileResponse(page)
    return {"service": "ANDREEVA HAIR LAB", "status": "starting"}


@app.get("/admin")
async def admin_app():
    page = STATIC_DIR / "admin.html"
    if page.exists():
        return FileResponse(page)
    return {"service": "ANDREEVA HAIR LAB Admin", "status": "starting"}
