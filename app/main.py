"""FastAPI app: API routes plus background loops (NDR poller, no-reply reminders, opt-out retries)."""
import asyncio
import contextlib
import logging
import os

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse, RedirectResponse

from app.agent.llm import DeepSeekClassifier
from app.api import chat, conversations, eval_hooks
from app.api.auth import require_ops
from app.api.deps import set_service
from app.config import settings
from app.service import ConversationService
from app.store import open_store
from app.tms import TMSClient, TMSError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines include full URLs
log = logging.getLogger("main")

store = open_store(settings.database_url, settings.db_path)
llm = DeepSeekClassifier()
service = ConversationService(store, llm)
set_service(service)


async def _loop(name: str, seconds: float, fn):
    while True:
        try:
            await fn()
        except Exception as e:  # keep the loop alive whatever happens
            log.warning("%s failed: %s %s", name, type(e).__name__, getattr(e, "code", ""))
        await asyncio.sleep(seconds)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    # Always on: a STOP must reach the TMS even if it was down when the customer wrote.
    tasks = [asyncio.create_task(_loop("opt-out sync", 60, service.opt_out_sync_tick))]
    if settings.silence_check_enabled:
        tasks.append(asyncio.create_task(_loop("silence check", 60, service.silence_tick)))
    if settings.poller_enabled and settings.tms_api_key:
        tasks.append(asyncio.create_task(
            _loop("poller", settings.poll_interval_seconds, lambda: service.poll_once(settings.tms_api_key))))
    log.info("started: eval_hooks=%s poller=%s llm=%s", settings.enable_eval_hooks, settings.poller_enabled,
             llm.enabled)
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="Dellivery NDR rescue agent", lifespan=lifespan)
app.include_router(conversations.router)
app.include_router(conversations.webhook_router)
app.include_router(chat.router)
if settings.enable_eval_hooks:
    app.include_router(eval_hooks.router)

STATIC = os.path.join(os.path.dirname(__file__), "static")
# Browsers must re-check on every load, or the desk keeps using an old console after a deploy.
NO_CACHE = {"Cache-Control": "no-cache"}


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse("/ops")


@app.get("/ops", include_in_schema=False, dependencies=[Depends(require_ops)])
async def ops_console():
    return FileResponse(os.path.join(STATIC, "ops.html"), headers=NO_CACHE)


@app.get("/chat/{conversation_id}", include_in_schema=False)
async def customer_chat(conversation_id: str):
    return FileResponse(os.path.join(STATIC, "chat.html"), headers=NO_CACHE)


@app.get("/health")
async def health():
    return {"ok": True, "eval_hooks": settings.enable_eval_hooks, "poller": settings.poller_enabled,
            "llm": llm.enabled, "database": store.backend}


@app.get("/health/tms")
async def health_tms():
    """Reads one page of size 1 from the TMS to prove the key and network work."""
    try:
        async with TMSClient() as tms:
            body = await tms.list_ndrs(page=1, per_page=1)
        return {"ok": True, "open_ndrs": body.get("total")}
    except TMSError as e:
        return {"ok": False, "error": e.code, "message": e.message}
