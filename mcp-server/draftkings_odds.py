"""DraftKings spreads and lines — Docker MCP gateway or The Odds API."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
from typing import Any

import httpx

logger = logging.getLogger(__name__)

ODDS_API_BASE = "https://api.the-odds-api.com/v4"

LEAGUE_SPORT_KEYS = {
    "nba": "basketball_nba",
    "nfl": "americanfootball_nfl",
    "mlb": "baseball_mlb",
    "fifa": "soccer_fifa_world_cup",
    "f1": "motorsports_formula_one",
}

RACING_LEAGUES = {"f1"}
_DISCOVERED_MCP_TOOL: str | None = None


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def _parse_matchup_title(title: str) -> tuple[str, str] | None:
    if " @ " in title:
        away, home = title.split(" @ ", 1)
        return away.strip(), home.strip()
    return None


def _team_token_match(query: str, candidate: str) -> bool:
    nq, nc = _normalize(query), _normalize(candidate)
    if not nq or not nc:
        return False
    return nq in nc or nc in nq


def _event_matches_team_game(event: dict[str, Any], title: str) -> bool:
    matchup = _parse_matchup_title(title)
    if not matchup:
        return False
    away_q, home_q = matchup
    return _team_token_match(away_q, event.get("away_team", "")) and _team_token_match(
        home_q, event.get("home_team", "")
    )


def _event_matches_race(event: dict[str, Any], title: str) -> bool:
    combined = " ".join(
        str(event.get(key, "")) for key in ("home_team", "away_team", "sport_title")
    )
    event_norm = _normalize(combined)
    if not event_norm:
        return False
    skip = {"lenovo", "tag", "heuer", "grand", "prix", "formula", "race"}
    for token in re.findall(r"[a-z]{4,}", title.lower()):
        if token in skip:
            continue
        if _normalize(token) in event_norm:
            return True
    return False


def _format_american_price(price: float | int | None) -> str:
    if price is None:
        return ""
    value = int(price)
    return f"{value:+d}" if value > 0 else str(value)


def _extract_draftkings_markets(bookmakers: list[dict[str, Any]], racing: bool) -> dict[str, str]:
    dk = next((book for book in bookmakers if book.get("key") == "draftkings"), None)
    if not dk:
        return {}

    markets = {market["key"]: market for market in dk.get("markets", [])}
    if racing:
        h2h = markets.get("h2h")
        if not h2h:
            return {}
        favorites = sorted(h2h.get("outcomes", []), key=lambda row: row.get("price", 999))[:3]
        if not favorites:
            return {}
        lines = [
            f"{row.get('name', '?')} {_format_american_price(row.get('price'))}".strip()
            for row in favorites
        ]
        return {"text": "Race winner: " + " · ".join(lines), "market": "outright"}

    parts: list[str] = []
    spread = markets.get("spreads")
    if spread:
        for row in spread.get("outcomes", [])[:2]:
            point = row.get("point")
            point_text = f"{point:+.1f}" if isinstance(point, (int, float)) else str(point or "")
            parts.append(f"{row.get('name', '?')} {point_text}".strip())

    totals = markets.get("totals")
    if totals:
        point = next((row.get("point") for row in totals.get("outcomes", []) if row.get("point") is not None), None)
        if point is not None:
            parts.append(f"O/U {point}")

    if not parts:
        return {}
    return {"text": " · ".join(parts), "market": "spread"}


async def _discover_docker_odds_tool() -> str | None:
    global _DISCOVERED_MCP_TOOL
    if _DISCOVERED_MCP_TOOL:
        return _DISCOVERED_MCP_TOOL

    configured = os.getenv("DRAFTKINGS_MCP_TOOL", "").strip()
    if configured:
        _DISCOVERED_MCP_TOOL = configured
        return configured

    if not shutil.which("docker"):
        return None

    proc = await asyncio.create_subprocess_exec(
        "docker",
        "mcp",
        "tools",
        "ls",
        "--format",
        "json",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        logger.debug("Docker MCP tool discovery failed: %s", stderr.decode().strip())
        return None

    try:
        payload = json.loads(stdout.decode() or "[]")
    except json.JSONDecodeError:
        return None

    tools = payload if isinstance(payload, list) else payload.get("tools", [])
    keywords = ("draftkings", "odds", "spread", "sports_odds", "sports-odds")
    for tool in tools:
        name = str(tool.get("name") or tool.get("id") or "")
        haystack = f"{name} {tool.get('description', '')}".lower()
        if any(keyword in haystack for keyword in keywords):
            _DISCOVERED_MCP_TOOL = name
            return name
    return None


async def _fetch_docker_mcp(game: dict[str, Any], league: str) -> dict[str, Any] | None:
    tool = await _discover_docker_odds_tool()
    if not tool:
        return None

    payload = {
        "league": league,
        "game_id": game.get("id"),
        "title": game.get("title"),
        "venue": game.get("venue"),
        "sport": LEAGUE_SPORT_KEYS.get(league, league),
    }
    proc = await asyncio.create_subprocess_exec(
        "docker",
        "mcp",
        "tools",
        "call",
        tool,
        "--input",
        json.dumps(payload),
        "--format",
        "json",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        logger.debug("Docker MCP odds call failed: %s", stderr.decode().strip())
        return None

    try:
        result = json.loads(stdout.decode() or "{}")
    except json.JSONDecodeError:
        result = stdout.decode().strip()

    if isinstance(result, dict):
        text = result.get("text") or result.get("content") or result.get("result")
        if isinstance(text, list):
            text = " ".join(str(part) for part in text)
    else:
        text = str(result)

    text = (text or "").strip()
    if not text:
        return None

    return {
        "available": True,
        "provider": "DraftKings",
        "source": "docker_mcp",
        "text": text,
    }


async def _fetch_odds_api(game: dict[str, Any], league: str) -> dict[str, Any] | None:
    api_key = os.getenv("ODDS_API_KEY", "").strip()
    sport = LEAGUE_SPORT_KEYS.get(league)
    if not api_key or not sport:
        return None

    racing = league in RACING_LEAGUES
    markets = "h2h" if racing else "spreads,totals"
    params = {
        "apiKey": api_key,
        "regions": "us",
        "markets": markets,
        "bookmakers": "draftkings",
        "oddsFormat": "american",
    }

    async with httpx.AsyncClient(timeout=12.0) as client:
        response = await client.get(f"{ODDS_API_BASE}/sports/{sport}/odds", params=params)
        response.raise_for_status()
        events = response.json()

    title = game.get("title", "")
    match = None
    for event in events:
        if racing and _event_matches_race(event, title):
            match = event
            break
        if not racing and _event_matches_team_game(event, title):
            match = event
            break

    if not match:
        return None

    extracted = _extract_draftkings_markets(match.get("bookmakers", []), racing)
    if not extracted.get("text"):
        return None

    return {
        "available": True,
        "provider": "DraftKings",
        "source": "odds_api",
        **extracted,
    }


async def fetch_draftkings_odds(
    game: dict[str, Any],
    league: str,
    espn_fallback: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Prefer DraftKings via Docker MCP, then The Odds API, then ESPN consensus."""
    for fetcher in (_fetch_docker_mcp, _fetch_odds_api):
        try:
            result = await fetcher(game, league)
            if result and result.get("available"):
                return result
        except Exception as exc:
            logger.warning("DraftKings odds fetcher %s failed: %s", fetcher.__name__, exc)

    if espn_fallback and espn_fallback.get("available"):
        return {
            **espn_fallback,
            "provider": espn_fallback.get("provider", "ESPN"),
            "source": "espn",
        }

    if league in RACING_LEAGUES:
        return {
            "available": False,
            "provider": "DraftKings",
            "source": "unavailable",
            "text": "DraftKings F1 lines unavailable — start Docker MCP or set ODDS_API_KEY",
        }

    return {
        "available": False,
        "provider": "DraftKings",
        "source": "unavailable",
        "text": espn_fallback.get("text") if espn_fallback else "DraftKings lines unavailable",
    }
