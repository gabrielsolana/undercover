"""Start the existing claims agent from the local dashboard."""

import logging
import os
import sqlite3
import time
from http import HTTPStatus
from pathlib import Path
from threading import Lock
from typing import Literal

import httpx
from dotenv import dotenv_values
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel, ConfigDict, StrictBool

from agent.model_calls import ModelCalls, ProviderInterrupted
from agent.providers import (
    FREE_ROUTER,
    PAID_DEFAULT,
    ConfigurationError,
    ModelSettings,
    Provider,
    preflight,
    resolve_settings,
)
from agent.queue import run_queue, summarize
from backend.db import Db
from backend.run_models import NewRun

router = APIRouter(prefix="/api/agent")
Scope = Literal["next", "five", "all"]
LaunchState = Literal["idle", "running", "finished", "stopped"]
ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
LOGGER = logging.getLogger(__name__)
FIVE_CLAIMS = 5


class LaunchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Scope
    provider: Provider
    confirm_paid: StrictBool


class LaunchStatus(BaseModel):
    state: LaunchState
    message: str
    busy: bool


def dashboard_settings(provider: Provider) -> ModelSettings:
    """Use server-side model settings for the selected provider."""
    env = {
        key: value
        for key, value in dotenv_values(ENV_FILE).items()
        if value is not None
    }
    env.update(os.environ)
    if provider == "ollama" and not env.get("OLLAMA_MODEL", "").strip():
        raise ConfigurationError(
            "Set OLLAMA_MODEL to an installed tool-capable tag in .env."
        )
    models = {
        "openrouter-free": FREE_ROUTER,
        "openrouter": env.get("OPENROUTER_PAID_MODEL", "").strip() or PAID_DEFAULT,
        "ollama": env.get("OLLAMA_MODEL", ""),
    }
    return resolve_settings(env, provider=provider, model=models.get(provider))


def live_run(db: sqlite3.Connection) -> bool:
    """Check the lease so an abandoned CLI run does not block the dashboard."""
    return (
        db.execute(
            "SELECT 1 FROM runs WHERE state = 'active' AND lease_until > ?",
            (time.time(),),
        ).fetchone()
        is not None
    )


def dashboard_scope(db: sqlite3.Connection, scope: Scope) -> NewRun:
    """Map each button to a deterministic next claim or a queue cap."""
    row = db.execute(
        "SELECT claim_id FROM claims WHERE status = 'waiting' ORDER BY claim_id LIMIT 1"
    ).fetchone()
    if row is None:
        raise HTTPException(HTTPStatus.CONFLICT, "There are no waiting claims.")
    if scope == "next":
        return NewRun(claim_ids=[row["claim_id"]], limit=0)
    return NewRun(claim_ids=[], limit=FIVE_CLAIMS if scope == "five" else 0)


def run_agent(settings: ModelSettings, scope: NewRun, port: int) -> str:
    """Reuse the queue controller against this server's loopback port."""
    with (
        httpx.Client(trust_env=not settings.local) as inference,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=15
        ) as client,
    ):
        preflight(settings, inference)
        calls = ModelCalls.for_settings(settings, inference)
        run = run_queue(
            client,
            scope,
            worker=lambda: settings.make_model(inference),
            middleware=(calls,),
        )
        return f"{summarize(client, run)} {calls.summary()}"


class Launcher:
    """Track one dashboard job; SQLite still owns the queue and its run lease."""

    def __init__(self):
        self.lock = Lock()
        self.status = LaunchStatus(state="idle", message="", busy=False)

    def work(self, settings: ModelSettings, scope: NewRun, port: int) -> None:
        state: LaunchState = "stopped"
        try:
            message = run_agent(settings, scope, port)
            state = "finished"
        except (ConfigurationError, ProviderInterrupted) as error:
            message = str(error)
        except httpx.HTTPStatusError as error:
            message = (
                f"The queue could not be worked (HTTP {error.response.status_code})."
            )
        except Exception as error:
            LOGGER.error("Dashboard run stopped (%s)", type(error).__name__)
            message = "The agent stopped unexpectedly. Check the backend log."
        with self.lock:
            self.status = LaunchStatus(state=state, message=message, busy=False)


launcher = Launcher()


@router.get("/launch", operation_id="get_launch_status")
def get_launch_status(db: Db) -> LaunchStatus:
    """Read the status of the dashboard launcher and the active run lock."""
    with launcher.lock:
        return launcher.status.model_copy(
            update={"busy": launcher.status.busy or live_run(db)}
        )


@router.post("/launch", status_code=HTTPStatus.ACCEPTED, operation_id="launch_agent")
def launch_agent(
    launch: LaunchRequest, request: Request, jobs: BackgroundTasks, db: Db
) -> LaunchStatus:
    """Schedule a local dashboard run with the selected scope and provider."""
    if (
        request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}
        or request.headers.get("content-type", "").split(";", 1)[0]
        != "application/json"
    ):
        raise HTTPException(
            HTTPStatus.FORBIDDEN, "Use the local dashboard to launch the agent."
        )
    if launch.provider in {"anthropic", "openrouter"} and not launch.confirm_paid:
        raise HTTPException(
            HTTPStatus.BAD_REQUEST, "Confirm possible charges before launching."
        )
    server = request.scope.get("server")
    if server is None:
        raise HTTPException(
            HTTPStatus.SERVICE_UNAVAILABLE, "The local API address is unavailable."
        )
    with launcher.lock:
        if launcher.status.busy or live_run(db):
            raise HTTPException(HTTPStatus.CONFLICT, "An agent run is already active.")
        scope = dashboard_scope(db, launch.scope)
        try:
            settings = dashboard_settings(launch.provider)
        except ConfigurationError as error:
            raise HTTPException(HTTPStatus.UNPROCESSABLE_ENTITY, str(error)) from error
        launcher.status = LaunchStatus(
            state="running", message="Agent run started.", busy=True
        )
        jobs.add_task(launcher.work, settings, scope, server[1])
        return launcher.status
