"""FastAPI app: routes and static file serving."""

import asyncio
import json
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.agents import firefighter, learner, premortem
from app.config import settings
from app.democache import with_fallback, with_fallback_async
from app.memory import MemoryServiceError, aclose_memory_service, get_memory_service
from app.schemas import DiagnoseRequest, PremortemRequest, ResolveRequest
from scripts.seed import run_seed

_executor = ThreadPoolExecutor(max_workers=4)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
DEMO_SCENARIOS_PATH = Path(__file__).resolve().parent.parent / "data" / "demo_scenarios.json"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """The app shares one MemoryService (one Hindsight client) across all requests;
    close its HTTP session on shutdown instead of leaking it per-request."""
    yield
    await aclose_memory_service()


app = FastAPI(title="DéjàVu", lifespan=lifespan)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/health")
def health() -> dict:
    """Report service status and whether required API keys are configured."""
    return {
        "status": "ok",
        "hindsight_configured": bool(settings.hindsight_api_key and settings.hindsight_base_url),
        "groq_configured": bool(settings.groq_api_key),
    }


@app.get("/")
def index() -> FileResponse:
    """Serve the single-page UI."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/demo-scenarios")
def demo_scenarios() -> dict:
    """The holdout scenarios (not seeded into memory) the UI offers to load for a quick demo."""
    try:
        return json.loads(DEMO_SCENARIOS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"scenarios": []}


@app.post("/api/memory/seed")
def seed_memory(limit: int | None = None) -> dict:
    """Replay data/acme_pay.json into Hindsight, optionally only up through the Nth incident."""
    try:
        return run_seed(limit=limit, reset=False, show_progress=False)
    except MemoryServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/memory/stats")
def memory_stats() -> dict:
    """Local seed-progress counts plus Hindsight's own memory-unit total."""
    try:
        return get_memory_service().get_stats()
    except MemoryServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/memory/patterns")
def memory_patterns(refresh: bool = False) -> dict:
    """Recurring failure patterns Hindsight has consolidated. Served from a cache
    (data/patterns_cache.json) unless refresh=true or the cache is empty - the
    underlying reflect() call is slow, LLM-backed, and not worth rerunning on
    every tab load."""
    try:
        return {"patterns": get_memory_service().get_learned_patterns(force_refresh=refresh)}
    except MemoryServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/memory/reset")
def reset_memory() -> dict:
    """Delete and recreate the Acme Pay memory bank (for demo resets)."""
    try:
        get_memory_service().reset_bank()
    except MemoryServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"status": "reset"}


@app.post("/api/diagnose")
def diagnose(req: DiagnoseRequest) -> dict:
    """Firefighter mode: diagnose an alert, with or without memory. In DEMO_MODE, falls
    back to the last good cached response for this exact request if the live call
    fails or is too slow (see app.democache)."""
    def run() -> dict:
        return firefighter.diagnose(req.alert_text, req.logs, req.memory_on).model_dump()

    return with_fallback("diagnose", req.model_dump(), run, _executor, settings.demo_mode)


@app.post("/api/premortem")
def premortem_endpoint(req: PremortemRequest) -> dict:
    """Pre-mortem mode: assess the risk of a proposed deploy, with or without memory.
    In DEMO_MODE, falls back to the last good cached response for this exact request
    if the live call fails or is too slow (see app.democache)."""
    def run() -> dict:
        return premortem.assess(
            req.pr_title, req.pr_description, req.service, req.planned_time, req.memory_on
        ).model_dump()

    return with_fallback("premortem", req.model_dump(), run, _executor, settings.demo_mode)


@app.post("/api/resolve")
def resolve_endpoint(req: ResolveRequest) -> dict:
    """Learner mode: draft a post-mortem for a resolved incident and retain it into memory."""
    try:
        result = learner.resolve(req.incident, req.actual_root_cause, req.actual_fix)
    except MemoryServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"id": result["id"], "post_mortem": result["post_mortem"].model_dump()}


@app.post("/api/compare")
async def compare(req: DiagnoseRequest) -> dict:
    """Run firefighter diagnose with memory ON and OFF in parallel; for the side-by-side demo.
    In DEMO_MODE, falls back to the last good cached response for this exact request if
    the live calls fail or are too slow (see app.democache)."""
    async def run() -> dict:
        loop = asyncio.get_running_loop()
        on_future = loop.run_in_executor(_executor, firefighter.diagnose, req.alert_text, req.logs, True)
        off_future = loop.run_in_executor(_executor, firefighter.diagnose, req.alert_text, req.logs, False)
        memory_on, memory_off = await asyncio.gather(on_future, off_future)
        return {"memory_on": memory_on.model_dump(), "memory_off": memory_off.model_dump()}

    return await with_fallback_async("compare", req.model_dump(), run, settings.demo_mode)
