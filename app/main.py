"""App entry point: uvicorn app.main:app"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.agent import loop  # noqa: F401  (registers the agent definition)
from app.api import api, hooks
from app.panel import panel
from app.staff import screens

app = FastAPI(title="Backlog education agent")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.include_router(api)
app.include_router(hooks)
app.include_router(screens)
app.include_router(panel)


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/panel")


@app.get("/health", include_in_schema=False)
def health():
    return {"ok": True}
