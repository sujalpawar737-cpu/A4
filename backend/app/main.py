"""AdaptTwin API entrypoint.

    uvicorn app.main:app --reload --port 8000
"""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import db
from .api import router


async def _condition_monitor(interval_s: int):
    """The standing background process: re-evaluate every asset on a fixed cadence.

    This is the difference between a dashboard and an operating system for the plant.
    The same function is callable from the Alerts page ("Run condition check") so the
    behaviour is inspectable rather than magic. Alerts are deduplicated by the 24 h
    cooldown, so running this often is safe.
    """
    from .services import twin
    while True:
        try:
            await asyncio.sleep(interval_s)
            twin.refresh_alerts()
        except asyncio.CancelledError:
            raise
        except Exception:
            continue


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    task = None
    if os.getenv("ADAPTTWIN_AUTOMON", "1") == "1":
        interval = int(os.getenv("ADAPTTWIN_MONITOR_SECONDS", "900"))
        task = asyncio.create_task(_condition_monitor(interval))
    yield
    if task:
        task.cancel()


app = FastAPI(
    title="AdaptTwin — Manufacturing Operations Twin",
    description=("Data-sparse manufacturing intelligence: a twin that runs on the records a "
                 "factory already keeps — shift registers, machine logs and supervisor notes."),
    version="1.0.0",
    lifespan=lifespan,
)

# The frontend dev server and the preview proxy both need to reach this API.
origins = os.getenv("ADAPTTWIN_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if origins == ["*"] else origins,
    allow_origin_regex=r"https://.*\.e2b\.app|http://localhost:\d+|http://127\.0\.0\.1:\d+",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


@app.get("/")
def root():
    return {"service": "AdaptTwin API", "docs": "/docs", "health": "/api/health"}
