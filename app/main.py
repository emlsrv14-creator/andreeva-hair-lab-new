from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


app = FastAPI(
    title="ANDREEVA HAIR LAB API",
    version="0.1.0",
    description="Telegram Mini App and administration API",
    lifespan=lifespan,
)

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
