"""Inmarket sports cockpit — Thin ESPN helper for scorecard refresh (not routed through MCP)."""
import sys
import time
from pathlib import Path

import httpx

_MCP_DIR = Path(__file__).resolve().parent.parent / "mcp-server"
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))

from catalog import espn_path, league_model
from racing import fetch_racing_commentary, get_race_state_data

BASE = "https://site.api.espn.com/apis/site/v2/sports"

_cache: dict[str, tuple[float, dict]] = {}
_TTL = 60.0


async def fetch_summary(game_id: str, league: str = "nba") -> dict:
    now = time.time()
    cached = _cache.get(game_id)
    if cached and now - cached[0] < _TTL:
        return cached[1]
    path = espn_path(league)
    url = f"{BASE}/{path}/summary"
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(url, params={"event": game_id})
        r.raise_for_status()
        data = r.json()
    _cache[game_id] = (now, data)
    return data


def _team_logo_url(team: dict) -> str | None:
    logo = team.get("logo")
    if logo:
        return logo
    for entry in team.get("logos") or []:
        rel = entry.get("rel") or []
        if "default" in rel and entry.get("href"):
            return entry["href"]
    for entry in team.get("logos") or []:
        if entry.get("href"):
            return entry["href"]
    return None


def game_state(summary: dict) -> dict:
    comp = summary.get("header", {}).get("competitions", [{}])[0]
    status = comp.get("status", {})
    teams = []
    for c in comp.get("competitors", []):
        t = c.get("team", {})
        teams.append({
            "abbreviation": t.get("abbreviation"),
            "name": t.get("displayName"),
            "score": c.get("score"),
            "homeAway": c.get("homeAway"),
            "winner": c.get("winner"),
            "linescores": [q.get("displayValue") for q in c.get("linescores", [])],
            "logo_url": _team_logo_url(t),
        })
    return {
        "model": "team",
        "status": status.get("type", {}).get("description"),
        "period": status.get("period"),
        "clock": status.get("displayClock"),
        "teams": teams,
    }


async def race_state(event_id: str, league: str = "f1") -> dict:
    return await get_race_state_data(event_id, league=league)


async def fetch_game_state(game_id: str, league: str = "nba") -> dict:
    if league_model(league) == "racing":
        return await race_state(game_id, league=league)
    summary = await fetch_summary(game_id, league=league)
    return game_state(summary)


def betting_odds(summary: dict) -> dict:
    pickcenter = summary.get("pickcenter", [])
    if not pickcenter:
        return {"available": False, "text": "No betting odds available for this game."}
    odds = pickcenter[0]
    provider = odds.get("provider", {}).get("name", "Consensus")
    spread = odds.get("details", "N/A")
    over_under = odds.get("overUnder", "N/A")
    return {
        "available": True,
        "provider": provider,
        "spread": spread,
        "over_under": over_under,
        "text": f"Spread: {spread} | O/U: {over_under} ({provider})",
    }


def racing_odds_unavailable() -> dict:
    return {
        "available": False,
        "text": "Markets unavailable for F1 sessions",
    }


def recent_plays(summary: dict, count: int = 8) -> dict:
    """Normalize play-by-play (US sports) or live commentary (soccer) into a feed."""
    plays = summary.get("plays", []) or []
    if plays:
        lines = []
        for play in plays[-count:]:
            period = play.get("period", {}).get("number", "?")
            clock = play.get("clock", {}).get("displayValue", "")
            text = play.get("text", "")
            score = f"{play.get('awayScore', '')}-{play.get('homeScore', '')}"
            lines.append(f"Q{period} {clock} ({score}): {text}")
        return {"available": True, "text": "\n".join(lines), "lines": lines}

    commentary = summary.get("commentary", []) or []
    if commentary:
        lines = []
        for item in commentary[-count:]:
            minute = (item.get("time") or {}).get("displayValue", "")
            text = item.get("text", "")
            if minute:
                lines.append(f"{minute}: {text}")
            elif text:
                lines.append(text)
        if lines:
            return {"available": True, "text": "\n".join(lines), "lines": lines}

    key_events = summary.get("keyEvents", []) or []
    if key_events:
        lines = []
        for event in key_events[-count:]:
            clock = (event.get("clock") or {}).get("displayValue", "")
            label = (event.get("type") or {}).get("text", "Event")
            if clock:
                lines.append(f"{clock}: {label}")
            else:
                lines.append(label)
        if lines:
            return {"available": True, "text": "\n".join(lines), "lines": lines}

    comp = summary.get("header", {}).get("competitions", [{}])[0]
    status = (comp.get("status") or {}).get("type", {}).get("description", "")
    if status and status.lower() in {"scheduled", "pre-game", "pre"}:
        return {
            "available": False,
            "text": "Live commentary will populate when the match kicks off.",
            "lines": [],
        }

    return {
        "available": False,
        "text": "No live commentary available for this fixture yet.",
        "lines": [],
    }


async def fetch_player_stats(game_id: str, player_name: str, league: str = "nba") -> dict:
    summary = await fetch_summary(game_id, league=league)
    from players import build_player_stats

    return await build_player_stats(summary, player_name, league)


async def fetch_driver_result(event_id: str, driver_name: str, league: str = "f1") -> dict:
    from racing import (
        fetch_racing_scoreboard,
        find_driver_in_event,
        find_event,
        format_driver_result_text,
    )

    q = driver_name.strip()
    if not q:
        return {"available": False, "text": "Enter a driver name to search."}
    scoreboard = await fetch_racing_scoreboard(league)
    event = find_event(scoreboard, event_id)
    if not event:
        return {"available": False, "text": f"Race event '{event_id}' not found."}
    driver, competition, note = find_driver_in_event(event, q)
    if not competition:
        return {"available": False, "text": "No session data available for this race weekend."}
    if not driver:
        return {"available": False, "text": f"Driver '{driver_name}' not found in this session."}
    return {
        "available": True,
        "player": driver.get("name"),
        "headshot_url": driver.get("logo_url"),
        "constructor_logo_url": driver.get("constructor_logo_url"),
        "team": driver.get("team"),
        "team_color": driver.get("team_color"),
        "text": format_driver_result_text(event, competition, driver, preamble=note),
    }



async def fetch_schedule(game_id: str, league: str = "nba") -> dict:
    from schedule import build_schedule

    return await build_schedule(game_id, league=league)


async def fetch_live_commentary(game_id: str, league: str, count: int = 8) -> dict:
    if league_model(league) == "racing":
        return await fetch_racing_commentary(game_id, league=league, count=count)
    summary = await fetch_summary(game_id, league=league)
    return recent_plays(summary, count=count)


def racing_plays_unavailable() -> dict:
    return {
        "available": False,
        "text": "Session feed unavailable.",
        "lines": [],
    }


async def fetch_stadium_weather(latitude: float, longitude: float) -> dict:
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={latitude}&longitude={longitude}"
        "&current=temperature_2m,precipitation,wind_speed_10m"
        "&temperature_unit=fahrenheit&wind_speed_unit=mph"
    )
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(url)
        r.raise_for_status()
        data = r.json()
    current = data.get("current", {})
    temp = current.get("temperature_2m")
    wind = current.get("wind_speed_10m")
    precip = current.get("precipitation")
    return {
        "temperature_f": temp,
        "wind_mph": wind,
        "precipitation_in": precip,
        "text": f"{temp}°F, Wind {wind} mph, Precip {precip} in",
    }
