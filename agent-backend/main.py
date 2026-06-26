"""Inmarket sports cockpit — FastAPI agent backend (LangChain + MCP, SSE chat)."""
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import espn
import games
from draftkings_odds import fetch_draftkings_odds
from engagement import build_engagement_hub
from games import league_model
from agent import stream_agent_response
from catalog_service import get_game_directory
from direct_tools import build_direct_tools
from mcp_client import McpSessionManager
from voice_live import handle_voice_live

load_dotenv(override=True)

logger = logging.getLogger(__name__)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
mcp_manager = McpSessionManager()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not os.environ.get("GEMINI_API_KEY"):
        logger.warning("GEMINI_API_KEY not set — /api/agent/chat will return 503")
    if os.getenv("VERCEL"):
        app.state.mcp_tools = build_direct_tools()
        app.state.tool_names = [t.name for t in app.state.mcp_tools]
        app.state.tools_mode = "direct"
        logger.info("Vercel runtime: using direct in-process tools")
    else:
        try:
            tools = await mcp_manager.start()
            app.state.mcp_tools = tools
            app.state.tool_names = [t.name for t in tools]
            app.state.tools_mode = "mcp"
            logger.info("MCP session started with tools: %s", app.state.tool_names)
        except Exception:
            logger.exception("Failed to start MCP session — falling back to in-process tools")
            app.state.mcp_tools = build_direct_tools()
            app.state.tool_names = [t.name for t in app.state.mcp_tools]
            app.state.tools_mode = "direct"
            logger.info("Direct tools loaded: %s", app.state.tool_names)
    app.state.catalog = {"status": "initializing", "games": [], "leagues": [], "by_league": {}}
    app.state.game_index = {}
    try:
        directory = await get_game_directory(bool(app.state.mcp_tools))
        _sync_catalog_state(app, directory)
        logger.info("Catalog loaded: %d games", len(directory.get("games", [])))
    except Exception:
        logger.exception("Failed to load game catalog on startup")
    yield
    await mcp_manager.stop()


app = FastAPI(title="Inmarket sports cockpit", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    game_id: str | None = None
    conversation_id: str | None = None


class WatchPartyRequest(BaseModel):
    game_id: str
    platform: str = "Discord"


def _sync_catalog_state(app: FastAPI, directory: dict) -> None:
    app.state.catalog = directory
    app.state.game_index = {g["id"]: g for g in directory.get("games", [])}


def _resolve_league(app: FastAPI, game_id: str | None, league: str | None = None) -> str:
    if league:
        return league
    game = _lookup_game(app, game_id)
    if game and game.get("league"):
        return game["league"]
    for g in (getattr(app.state, "catalog", {}) or {}).get("games") or []:
        if str(g.get("id")) == str(game_id):
            return g.get("league", "nba")
    return "nba"


def _lookup_game(app: FastAPI, game_id: str | None) -> dict | None:
    if game_id:
        hit = getattr(app.state, "game_index", {}).get(game_id)
        if hit:
            return hit
        return games.get(game_id)
    return None


def _default_game(app: FastAPI) -> dict | None:
    catalog = getattr(app.state, "catalog", {})
    default_id = catalog.get("default")
    return _lookup_game(app, default_id) or (catalog.get("games") or [None])[0]


@app.get("/")
async def index():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/health")
async def health():
    tools = getattr(app.state, "mcp_tools", [])
    return {
        "status": "ok",
        "mcp_connected": bool(tools),
        "tools_mode": getattr(app.state, "tools_mode", "unknown"),
        "tools": getattr(app.state, "tool_names", []),
        "gemini_configured": bool(os.environ.get("GEMINI_API_KEY")),
    }


@app.get("/api/games")
async def list_games():
    """Dynamic game directory — aggregated from catalog sync + ESPN scoreboards via MCP layer."""
    mcp_connected = bool(getattr(app.state, "mcp_tools", []))
    directory = await get_game_directory(mcp_connected)
    _sync_catalog_state(app, directory)
    return directory


@app.get("/api/game-state")
async def game_state_api(game_id: str, league: str | None = None):
    league = _resolve_league(app, game_id, league)
    try:
        state = await espn.fetch_game_state(game_id, league=league)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"state": state}


@app.get("/api/stadium-weather")
async def stadium_weather_api(game_id: str):
    game = _lookup_game(app, game_id)
    if not game or game.get("latitude") is None or game.get("longitude") is None:
        raise HTTPException(status_code=404, detail="Stadium coordinates not found for game")
    try:
        weather = await espn.fetch_stadium_weather(game["latitude"], game["longitude"])
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"weather": weather, "venue": game.get("venue")}


@app.get("/api/betting-odds")
async def betting_odds_api(game_id: str, league: str | None = None):
    league = _resolve_league(app, game_id, league)
    game = _lookup_game(app, game_id) or {}
    espn_fallback = None
    if league_model(league) != "racing":
        try:
            summary = await espn.fetch_summary(game_id, league=league)
            espn_fallback = espn.betting_odds(summary)
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
    else:
        espn_fallback = espn.racing_odds_unavailable()
    odds = await fetch_draftkings_odds(game, league, espn_fallback)
    return {"odds": odds}


@app.get("/api/recent-plays")
async def recent_plays_api(game_id: str, league: str | None = None):
    league = _resolve_league(app, game_id, league)
    try:
        return {"plays": await espn.fetch_live_commentary(game_id, league=league)}
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


@app.get("/api/player-stats")
async def player_stats_api(game_id: str, player_name: str, league: str | None = None):
    league = _resolve_league(app, game_id, league)
    if league_model(league) == "racing":
        try:
            stats = await espn.fetch_driver_result(game_id, player_name, league=league)
        except Exception as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        return {"stats": stats}
    try:
        stats = await espn.fetch_player_stats(game_id, player_name, league=league)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"stats": stats}


@app.get("/api/schedule")
async def schedule_api(game_id: str, league: str | None = None):
    league = _resolve_league(app, game_id, league)
    try:
        schedule = await espn.fetch_schedule(game_id, league=league)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"schedule": schedule}


@app.post("/api/watch-party")
async def watch_party_api(body: WatchPartyRequest):
    game = _lookup_game(app, body.game_id)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    try:
        hub = build_engagement_hub(body.game_id, body.platform)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"watch_party": hub}


@app.post("/api/agent/chat")
async def agent_chat(body: ChatRequest):
    if not os.environ.get("GEMINI_API_KEY"):
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY not set on server")
    mcp_tools = getattr(app.state, "mcp_tools", [])
    if not mcp_tools:
        raise HTTPException(status_code=503, detail="MCP tools not loaded")

    game = _lookup_game(app, body.game_id) or _default_game(app)
    if not game:
        raise HTTPException(status_code=404, detail="No active games in catalog")

    async def generate():
        async for chunk in stream_agent_response(mcp_tools, game, body.message):
            yield chunk

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.websocket("/ws/live")
async def ws_live(ws: WebSocket):
    mcp_tools = getattr(app.state, "mcp_tools", [])
    await handle_voice_live(
        ws,
        mcp_tools=mcp_tools,
        lookup_game=lambda game_id: _lookup_game(app, game_id),
        default_game=lambda: _default_game(app),
    )
