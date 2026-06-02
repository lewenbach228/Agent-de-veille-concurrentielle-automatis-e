import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response

from .config import settings
from .db.postgres import init_db, close_db
from .db.redis import init_redis, close_redis
from .api.routes import router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logging.getLogger("app").setLevel(logging.DEBUG)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db(settings.postgres_dsn)
    await init_redis(settings.redis_dsn)
    yield
    await close_db()
    await close_redis()


app = FastAPI(
    title=settings.app_name,
    docs_url="/docs",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

import os

_templates_dir = os.path.join(os.path.dirname(__file__), "templates")

def _load_html(name: str) -> str:
    path = os.path.join(_templates_dir, name)
    with open(path, encoding="utf-8") as f:
        return f.read()

ANALYZE_HTML = _load_html("analyze.html")
DASHBOARD_HTML = _load_html("dashboard.html")


@app.get("/")
async def dashboard():
    return HTMLResponse(DASHBOARD_HTML, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@app.get("/analyze")
async def analyze_page(url: str = "", notes: str = ""):
    return HTMLResponse(ANALYZE_HTML, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
