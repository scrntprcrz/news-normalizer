import asyncio
import json
import os
from contextlib import asynccontextmanager
from importlib.resources import files

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from pathlib import Path

from .graph_api import router as graph_router
from .graph_storage import initialize_graph
from .events import ChangeBus
from .enrichment import enrich_article
from .pipeline import (
    ExtractionError,
    extract_from_html_detailed,
    extract_news_detailed,
)
from .storage import MODES, SQLiteStore
from .url_validation import validate_url
from .worker import JobWorker


@asynccontextmanager
async def lifespan(app):
    database_path = os.getenv("NEWS_DB_PATH", "data/news.sqlite3")
    app.state.store = SQLiteStore(database_path)
    initialize_graph(app.state.store)
    app.state.change_bus = ChangeBus()
    app.state.store.on_change = app.state.change_bus.publish
    app.state.worker = JobWorker(app.state.store)
    app.state.worker.start()
    try:
        yield
    finally:
        app.state.worker.stop()


app = FastAPI(title="News URL Normalizer", version="1.0.0", lifespan=lifespan)
app.include_router(graph_router)


class ExtractionRequest(BaseModel):
    url: str


class HTMLExtractionRequest(BaseModel):
    url: str
    html: str


class BatchRequest(BaseModel):
    urls: list[str]
    mode: str = "fallback"
    retry: bool = False


class ReprocessNlpRequest(BaseModel):
    url: str


class BraveResultRequest(BaseModel):
    url: str
    leaseToken: str
    html: str | None = None
    error: str | None = None


def authenticate(x_api_key: str | None = Header(default=None)):
    configured_key = os.environ.get("NEWS_NORMALIZER_API_KEY")
    if configured_key:
        import hmac

        if not x_api_key or not hmac.compare_digest(x_api_key, configured_key):
            raise HTTPException(status_code=401, detail="X-API-Key inválida.")


def read_html(name):
    return files("news_normalizer").joinpath("static", name).read_text(encoding="utf-8")


def store_for(app):
    return app.state.store


@app.get("/", response_class=HTMLResponse)
def index():
    return read_html("index.html")


@app.get("/results", response_class=HTMLResponse)
def results_page():
    built_index = Path(__file__).resolve().parents[2] / "web" / "dist" / "index.html"
    if built_index.resolve().exists():
        return FileResponse(built_index.resolve())
    return read_html("results.html")


@app.get("/import", response_class=HTMLResponse)
def browser_import():
    return read_html("import.html")


@app.post("/extract", dependencies=[Depends(authenticate)])
async def extract(request: ExtractionRequest):
    try:
        url = validate_url(request.url)
        output = await run_in_threadpool(extract_news_detailed, url)
        app.state.store.save_extraction(url, "lightpanda", output)
        return {"newsArticle": output["newsArticle"], "trafilatura": output["trafilatura"], "nlp": output.get("nlp", {})}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except ExtractionError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.post("/extract/html", dependencies=[Depends(authenticate)])
async def extract_html(request: HTMLExtractionRequest):
    try:
        url = validate_url(request.url)
        output = await run_in_threadpool(extract_from_html_detailed, url, request.html)
        app.state.store.save_extraction(url, "brave", output)
        return {"newsArticle": output["newsArticle"], "trafilatura": output["trafilatura"], "nlp": output.get("nlp", {})}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except ExtractionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/jobs", dependencies=[Depends(authenticate)], status_code=202)
def enqueue(request: BatchRequest):
    if request.mode not in MODES:
        raise HTTPException(status_code=422, detail="mode debe ser fallback, both, brave o lightpanda.")
    if not 1 <= len(request.urls) <= 100:
        raise HTTPException(status_code=422, detail="Envía entre 1 y 100 URLs por petición.")
    try:
        urls = [validate_url(url) for url in request.urls]
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    result = app.state.store.upsert_urls(urls, request.mode, request.retry)
    app.state.worker.wake()
    return {**result, "mode": request.mode, "message": "URLs añadidas a la cola."}


@app.post("/nlp/reprocess", dependencies=[Depends(authenticate)])
async def reprocess_existing_nlp(request: ReprocessNlpRequest):
    try:
        url = validate_url(request.url)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    stored = await run_in_threadpool(app.state.store.get_article, url)
    if stored is None:
        raise HTTPException(status_code=404, detail="URL no encontrada.")
    updated_sources = []
    for source, payload in stored["sources"].items():
        enriched = await run_in_threadpool(enrich_article, payload["newsArticle"], payload["trafilatura"])
        if await run_in_threadpool(app.state.store.update_nlp, url, source, enriched):
            updated_sources.append(source)
    return {"url": url, "updatedSources": updated_sources}


@app.get("/articles", dependencies=[Depends(authenticate)])
def list_articles(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status: str | None = None,
):
    return app.state.store.list_articles(limit=limit, offset=offset, status=status)


@app.get("/queue/state", dependencies=[Depends(authenticate)])
def queue_state():
    return app.state.store.queue_snapshot()


async def stream_queue_changes(request: Request):
    changes = app.state.change_bus.subscribe()
    try:
        snapshot = await run_in_threadpool(app.state.store.queue_snapshot)
        yield f"event: queue\ndata: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
        while not await request.is_disconnected():
            await changes.get()
            snapshot = await run_in_threadpool(app.state.store.queue_snapshot)
            yield f"event: queue\ndata: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
    finally:
        app.state.change_bus.unsubscribe(changes)


@app.get("/queue/events", dependencies=[Depends(authenticate)])
async def queue_events(request: Request):
    return StreamingResponse(
        stream_queue_changes(request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


def websocket_allowed(websocket: WebSocket):
    import hmac

    secret = os.getenv("NEWS_NORMALIZER_API_KEY")
    return not secret or hmac.compare_digest(websocket.query_params.get("key", ""), secret)


@app.websocket("/ws/queue")
async def queue_websocket(websocket: WebSocket):
    if not websocket_allowed(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    changes = app.state.change_bus.subscribe()
    receiver = asyncio.create_task(websocket.receive())
    notifier = asyncio.create_task(changes.get())
    try:
        await websocket.send_json({"type": "queue", "data": await run_in_threadpool(app.state.store.queue_snapshot)})
        while True:
            completed, _ = await asyncio.wait({receiver, notifier}, return_when=asyncio.FIRST_COMPLETED)
            if receiver in completed:
                message = receiver.result()
                if message["type"] == "websocket.disconnect":
                    break
                receiver = asyncio.create_task(websocket.receive())
            if notifier in completed:
                notifier.result()
                notifier = asyncio.create_task(changes.get())
                await websocket.send_json({"type": "queue", "data": await run_in_threadpool(app.state.store.queue_snapshot)})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        receiver.cancel()
        notifier.cancel()
        app.state.change_bus.unsubscribe(changes)


@app.websocket("/ws/extension")
async def extension_websocket(websocket: WebSocket):
    if not websocket_allowed(websocket):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    changes = app.state.change_bus.subscribe()
    active_job = None
    ready = False
    receive_task = asyncio.create_task(websocket.receive_json())
    change_task = asyncio.create_task(changes.get())
    try:
        while True:
            completed, _ = await asyncio.wait(
                {receive_task, change_task}, return_when=asyncio.FIRST_COMPLETED
            )
            if receive_task in completed:
                message = receive_task.result()
                receive_task = asyncio.create_task(websocket.receive_json())
                if message.get("type") == "ready":
                    if active_job is not None:
                        still_claimed = await run_in_threadpool(
                            app.state.store.validate_brave_claim,
                            active_job["url"], active_job["leaseToken"]
                        )
                        if not still_claimed:
                            active_job = None
                    ready = active_job is None
                elif message.get("type") == "stop":
                    ready = False
            if change_task in completed:
                change_task.result()
                change_task = asyncio.create_task(changes.get())
            if ready and active_job is None:
                active_job = await run_in_threadpool(app.state.store.claim_brave)
                if active_job is None:
                    await websocket.send_json({"type": "idle"})
                else:
                    ready = False
                    await websocket.send_json({"type": "job", "job": active_job})
    except (WebSocketDisconnect, RuntimeError, ValueError, ConnectionError):
        pass
    finally:
        receive_task.cancel()
        change_task.cancel()
        app.state.change_bus.unsubscribe(changes)
        if active_job is not None:
            await run_in_threadpool(
                app.state.store.release_brave, active_job["url"], active_job["leaseToken"]
            )


@app.get("/article", dependencies=[Depends(authenticate)])
def get_article(url: str):
    result = app.state.store.get_article(url)
    if result is None:
        raise HTTPException(status_code=404, detail="URL no encontrada.")
    return result


@app.get("/extension/next", dependencies=[Depends(authenticate)])
def next_for_brave():
    return {"job": app.state.store.claim_brave()}


@app.post("/extension/result", dependencies=[Depends(authenticate)])
async def save_brave_result(request: BraveResultRequest):
    try:
        url = validate_url(request.url)
        if not app.state.store.validate_brave_claim(url, request.leaseToken):
            raise HTTPException(status_code=409, detail="El trabajo no está asignado o venció su turno.")
        if request.error:
            app.state.store.record_failure(url, "brave", request.error, request.leaseToken)
            return {"ok": True, "status": app.state.store.get_article(url)["status"]}
        if not request.html:
            raise HTTPException(status_code=422, detail="Brave debe enviar html o error.")
        try:
            output = await run_in_threadpool(extract_from_html_detailed, url, request.html)
        except (ExtractionError, ValueError) as error:
            app.state.store.record_failure(url, "brave", str(error), request.leaseToken)
            return {"ok": True, "status": app.state.store.get_article(url)["status"], "error": str(error)}
        app.state.store.save_extraction(url, "brave", output, request.leaseToken)
        return {"ok": True, "status": "completed"}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def mount_osint_assets():
    from fastapi.staticfiles import StaticFiles

    directory = (Path(__file__).resolve().parents[2] / "web" / "dist" / "assets").resolve()
    if directory.exists():
        app.mount("/assets", StaticFiles(directory=directory), name="osint-assets")


mount_osint_assets()
