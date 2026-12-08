from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import contextlib
import json

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .service import PatternIntelligenceService
from .settings import PROJECT_ROOT
from .chart_stream import ChartHub, ChartSubscription, LoopbackOnly, PROTOCOL, allowed_origin, utc_now
from .request_limits import RequestBudget, validate_public_scope
from .news.service import NewsService
from .market_board import MarketBoard,DEFAULT_BOARD
from .analysis_work import AnalysisBusy
from . import watchlist

service = PatternIntelligenceService()
news_service = NewsService()
market_board = MarketBoard(lambda:service.data_client)
chart_hub = ChartHub(lambda sub: service.chart_symbol(sub.symbol, sub.period, sub.interval))


@asynccontextmanager
async def lifespan(app):
    global chart_hub, market_board
    if chart_hub.closed:
        chart_hub = ChartHub(lambda sub: service.chart_symbol(sub.symbol, sub.period, sub.interval))
    if market_board.closed:
        market_board = MarketBoard(lambda:service.data_client)
    async def update_news():
        while True:
            try:await asyncio.to_thread(news_service.refresh)
            except Exception:pass  # Per-source state records retrieval failures; chart must remain usable.
            await asyncio.sleep(120)
    news_task=asyncio.create_task(update_news())
    try:news_service.start_scoring()  # EAF-HAT loads and scores saved stories on a background thread
    except Exception:pass
    try:
        yield
    finally:
        news_task.cancel()
        await asyncio.gather(news_task,return_exceptions=True)
        try:
            await chart_hub.close()
        finally:
            market_board.close()


app = FastAPI(
    title="ArthaDesk Investor Research API",
    version="0.1.0",
    description="Local Indian-market news intelligence and chart research. No orders or combined price forecasts.",
    lifespan=lifespan,
)
WEB_DIR = PROJECT_ROOT / "web"
request_budget = RequestBudget()


@app.middleware('http')
async def prevent_stale_workspace(request, call_next):
    if request.url.path.startswith(("/api/chart/","/api/chat","/api/news","/api/market","/api/watchlist")) or request.url.path == "/scan":
        if not allowed_origin(request.headers.get("origin"),request.headers.get("host","")):
            return JSONResponse({"detail":"Use the dashboard's own origin."},status_code=403)
        peer=request.client.host if request.client else "unknown"
        if not request_budget.allow(peer):
            return JSONResponse({"detail":"Request limit reached; wait one minute."},status_code=429,
                                headers={"Retry-After":"60","Cache-Control":"no-store"})
    response = await call_next(request)
    # Local research UI/data must not silently reuse a previous code version.
    response.headers['Cache-Control'] = 'no-store'
    return response


app.add_middleware(LoopbackOnly)  # added last, so it runs first: HTTP, static files and WebSockets


class ScanRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=32, examples=["RELIANCE.NS"])
    period: str = Field(default="2y", pattern=r"^(max|[0-9]+(d|mo|y))$")
    interval: str = Field(default="1d")


class ChatRequest(BaseModel):
    model_config = {"extra": "forbid"}
    snapshot_id: str = Field(pattern=r"^[a-f0-9]{24}$")
    symbol: str = Field(min_length=1, max_length=32)
    interval: str = Field(min_length=1, max_length=8)
    question: str = Field(min_length=1, max_length=600)
    previous_topic: str = Field(default="overview", max_length=24)
    previous_question: str = Field(default="", max_length=600)


class NewsQuestion(BaseModel):
    model_config={"extra":"forbid"}
    brief_id:str=Field(pattern=r'^[a-f0-9]{24}$')
    question:str=Field(min_length=1,max_length=400)


@app.get('/api/market')
def market_catalog():
    return market_board.catalog()


@app.get('/api/market/quotes')
def market_quotes(symbols:str=Query(default=','.join(DEFAULT_BOARD),max_length=260)):
    try:return market_board.quotes(symbols)
    except ValueError as error:raise HTTPException(status_code=400,detail=str(error)) from error


@app.get('/api/watchlist/summary')
def watchlist_summary(symbols:str=Query(default='')):
    try:chosen=watchlist.parse_symbols(symbols)
    except ValueError as error:raise HTTPException(status_code=400,detail=str(error)) from error
    return watchlist.summary(chosen,news_service,service.data_client)


@app.get('/api/news/stock/{symbol}')
def stock_news(symbol:str):
    if len(symbol)>32:raise HTTPException(status_code=400,detail='Stock symbol is too long.')
    try:return news_service.stock_brief(symbol)
    except ValueError as error:raise HTTPException(status_code=400,detail=str(error)) from error
    except Exception as error:raise HTTPException(status_code=503,detail='Stock news is unavailable. The chart remains independent.') from error


@app.get('/api/news')
def news_brief(symbol:str=Query(default='ALL',max_length=32)):
    try:return news_service.brief(symbol.upper())
    except ValueError as error:raise HTTPException(status_code=400,detail=str(error)) from error
    except Exception as error:raise HTTPException(status_code=503,detail='News temporarily unavailable; technical charts remain separate.') from error


@app.get('/api/news/sources')
def news_sources():
    return {'sources':news_service.sources(),'claims_independently_verified':False}


@app.post('/api/news/explain')
def news_explain(body:NewsQuestion):
    if not body.question.strip():raise HTTPException(status_code=400,detail='Ask a question first.')
    try:return news_service.explain(body.brief_id,body.question.strip())
    except LookupError as error:raise HTTPException(status_code=409,detail=str(error)) from error


@app.get("/api/chat/status")
def chat_status():
    return service.chat.status()


@app.post("/api/chat")
def chart_chat(body: ChatRequest, request: Request):
    if not allowed_origin(request.headers.get("origin"), request.headers.get("host", "")):
        raise HTTPException(status_code=403, detail="Use the chart's own origin for chat.")
    if not body.question.strip():
        raise HTTPException(status_code=400, detail="Ask a question first.")
    try:
        return service.chat.answer(body.snapshot_id, body.symbol, body.interval, body.question.strip(), body.previous_topic, body.previous_question)
    except LookupError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "technical-pattern-intelligence"}


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


def chart(
    symbol: str,
    period: str = Query(default="2y", pattern=r"^(max|[0-9]+(d|mo|y))$"),
    interval: str = Query(default="1d"),
) -> dict:
    try:
        validate_public_scope(symbol,period,interval)
        return service.chart_symbol(symbol.upper(), period, interval)
    except AnalysisBusy as error:
        raise HTTPException(status_code=503, detail=str(error), headers={"Retry-After":"5"}) from error
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail="Market-data retrieval or analysis failed. Try again later.") from error


@app.get("/api/chart/{symbol}")
def chart_route(
    symbol: str,
    period: str = Query(default="2y", pattern=r"^(max|[0-9]+(d|mo|y))$"),
    interval: str = Query(default="1d"),
) -> Response:
    # A 2-year reply is about 17 MB. It is already plain JSON data, so encode it once instead of copying it first.
    body = json.dumps(chart(symbol, period, interval), default=jsonable_encoder, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"))
    return Response(body.encode("utf-8"), media_type="application/json")


@app.get("/api/model-status")
def model_status() -> dict:
    return {**service.model_status(),'news_model':news_service.sentiment.status(),
            'technical_news_fusion':'not_enabled'}


@app.get("/api/readiness")
def release_readiness() -> dict:
    from .assurance import readiness
    return readiness()


@app.get("/api/transport")
async def transport_status():
    return {**chart_hub.status(),"recognition_work":service.analysis_work.status()}


@app.websocket("/ws/chart/{symbol}")
async def chart_socket(websocket: WebSocket, symbol: str):
    if not allowed_origin(websocket.headers.get("origin"), websocket.headers.get("host", "")):
        await websocket.close(code=1008)
        return
    try:
        subscription = ChartSubscription.parse(symbol, dict(websocket.query_params))
    except ValueError:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    try:
        queue = await chart_hub.subscribe(subscription)
    except RuntimeError:
        await websocket.close(code=1013)
        return
    tasks = []
    try:
        await websocket.send_json({"type": "hello", "protocol": PROTOCOL,
                                   "subscription": subscription.as_dict(),
                                   "upstream": "periodic_rest_candles", "broker_tick_stream": False})

        async def send_updates():
            while True:
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    message = {"type": "heartbeat", "protocol": PROTOCOL, "server_time_utc": utc_now()}
                await asyncio.wait_for(websocket.send_json(message), timeout=10)

        async def receive_control():
            while True:
                text = await websocket.receive_text()
                if len(text) > 1024:
                    await websocket.close(code=1008)
                    return
                try:
                    message = json.loads(text)
                except json.JSONDecodeError:
                    message = None
                if not isinstance(message, dict) or message.get("type") != "ping":
                    await websocket.close(code=1008)
                    return

        tasks = [asyncio.create_task(send_updates()), asyncio.create_task(receive_control())]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (WebSocketDisconnect, OSError, RuntimeError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await chart_hub.unsubscribe(subscription, queue)
        with contextlib.suppress(WebSocketDisconnect, OSError, RuntimeError):
            await websocket.close()


@app.get("/api/patterns")
def pattern_catalog() -> dict:
    """Local educational catalog; never requires a market-data download."""
    return {'patterns':service.detector.available_patterns()}


@app.post("/scan")
def scan(request: ScanRequest) -> dict:
    try:
        validate_public_scope(request.symbol,request.period,request.interval)
        return service.scan_symbol(request.symbol.upper(), request.period, request.interval)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except Exception as error:  # Provider errors must not disclose internal paths or stack traces.
        raise HTTPException(status_code=502, detail="Market-data retrieval or analysis failed. Try again later.") from error


app.mount("/assets", StaticFiles(directory=WEB_DIR), name="assets")
