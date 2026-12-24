"""ZKPanel Admin — FastAPI entrypoint for ZKTeco inBio460."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.auth import ensure_default_admin
from app.config import settings
from app.database import init_db
from app.driver.inbio_native import InBioManager
from app.routers import (
    access_router,
    auth_router,
    doors_router,
    events_router,
    panel_router,
    users_router,
)
from app.services.poller import RTLogPoller
from app.services.sync_service import pull_all_from_panel
from app.version import get_version

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("zkpanel")

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    ensure_default_admin()

    panel = InBioManager(
        host=settings.PANEL_IP,
        port=settings.PANEL_PORT,
        password=settings.PANEL_PASSWORD,
        timeout=settings.PANEL_TIMEOUT,
    )
    app.state.panel = panel

    # Initial non-blocking sync on startup so SQLite has users/doors/timezones immediately
    try:
        summary = await asyncio.to_thread(pull_all_from_panel, panel)
        logger.info("Sincronización inicial completada: %s", summary["counts"])
    except Exception as exc:
        logger.warning("No se pudo sincronizar al iniciar (el panel puede estar offline): %s", exc)

    poller = RTLogPoller(panel)
    app.state.poller = poller
    poller.start(asyncio.get_running_loop())

    yield

    poller.stop()
    panel.close()


app = FastAPI(title=settings.APP_NAME, version=get_version(), lifespan=lifespan)

app.include_router(auth_router.router)
app.include_router(panel_router.router)
app.include_router(doors_router.router)
app.include_router(users_router.router)
app.include_router(access_router.router)
app.include_router(events_router.router)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_index():
    ver = get_version()
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace("{{APP_VERSION}}", ver)
    html = html.replace('href="/static/styles.css"', f'href="/static/styles.css?v={ver}"')
    html = html.replace('src="/static/app.js"', f'src="/static/app.js?v={ver}"')
    return HTMLResponse(
        content=html,
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )
