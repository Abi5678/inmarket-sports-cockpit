"""Inmarket sports cockpit — Schedule helpers for F1 sessions and team league matches."""

from __future__ import annotations

import time

import httpx

from catalog import ESPN_BASE, LEAGUE_META, espn_path, league_model
from racing import fetch_racing_scoreboard, find_event

_scoreboard_cache: dict[str, tuple[float, dict]] = {}
_TTL = 60.0

_SESSION_LABELS: dict[str, tuple[str, str]] = {
    "FP1": ("FP1", "Free Practice 1"),
    "FP2": ("FP2", "Free Practice 2"),
    "FP3": ("FP3", "Free Practice 3"),
    "QUAL": ("Qualifying", "Qualifying"),
    "SQ": ("Sprint Qualifying", "Sprint Qualifying"),
    "SPRINT": ("Sprint", "Sprint Race"),
    "RACE": ("Race", "Grand Prix"),
}


async def _fetch_team_scoreboard(league: str) -> dict:
    now = time.time()
    cached = _scoreboard_cache.get(league)
    if cached and now - cached[0] < _TTL:
        return cached[1]
    path = espn_path(league)
    url = f"{ESPN_BASE}/{path}/scoreboard"
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(url)
        r.raise_for_status()
        data = r.json()
    _scoreboard_cache[league] = (now, data)
    return data


def _session_labels(comp: dict) -> tuple[str, str]:
    abbr = ((comp.get("type") or {}).get("abbreviation") or "Session").upper()
    text = ((comp.get("type") or {}).get("text") or "").strip()
    if abbr in _SESSION_LABELS:
        return _SESSION_LABELS[abbr]
    if text:
        return abbr, text
    return abbr, abbr


def _comp_status(comp: dict) -> tuple[str, str]:
    status = (comp.get("status") or {}).get("type") or {}
    state = status.get("state") or "pre"
    detail = status.get("shortDetail") or status.get("description") or "Scheduled"
    return state, detail


def _build_f1_schedule(event: dict) -> dict:
    items: list[dict] = []
    has_live = any(_comp_status(c)[0] == "in" for c in (event.get("competitions") or []))
    first_upcoming = True

    for comp in event.get("competitions") or []:
        label, sublabel = _session_labels(comp)
        state, detail = _comp_status(comp)
        current = state == "in"
        if not has_live and state == "pre" and first_upcoming:
            current = True
            first_upcoming = False
        items.append({
            "label": label,
            "sublabel": sublabel,
            "date": comp.get("date") or event.get("date"),
            "status": detail,
            "state": state,
            "current": current,
        })

    return {
        "available": True,
        "kind": "f1",
        "title": event.get("shortName") or event.get("name") or "Race Weekend",
        "items": items,
    }


def _match_label(event: dict) -> str:
    comp = (event.get("competitions") or [{}])[0]
    competitors = comp.get("competitors") or []
    if len(competitors) >= 2:
        away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[0])
        home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[1])
        away_name = (away.get("team") or {}).get("displayName") or "Away"
        home_name = (home.get("team") or {}).get("displayName") or "Home"
        return f"{away_name} vs {home_name}"
    return event.get("shortName") or event.get("name") or "Match"


def _event_state(event: dict) -> str:
    comp = (event.get("competitions") or [{}])[0]
    return ((comp.get("status") or {}).get("type") or {}).get("state") or "pre"


def _event_status(event: dict) -> str:
    comp = (event.get("competitions") or [{}])[0]
    status = (comp.get("status") or {}).get("type") or {}
    return status.get("shortDetail") or status.get("description") or "Scheduled"


def _build_team_schedule(scoreboard: dict, game_id: str, league: str) -> dict:
    events = scoreboard.get("events") or []
    ranked: list[tuple[int, str, dict]] = []
    for event in events:
        eid = str(event.get("id") or "")
        if not eid:
            continue
        state = _event_state(event)
        rank = {"in": 0, "pre": 1, "post": 2}.get(state, 3)
        ranked.append((rank, event.get("date") or "", event))

    ranked.sort(key=lambda row: (row[0], row[1]))

    items: list[dict] = []
    for _, _, event in ranked[:8]:
        eid = str(event.get("id"))
        state = _event_state(event)
        items.append({
            "label": _match_label(event),
            "sublabel": event.get("shortName") or "",
            "date": event.get("date"),
            "status": _event_status(event),
            "state": state,
            "current": eid == str(game_id),
            "game_id": eid,
        })

    if not items:
        return {
            "available": False,
            "kind": "matches",
            "title": LEAGUE_META.get(league.lower(), {}).get("label", league.upper()),
            "items": [],
            "text": "No upcoming matches in the schedule feed.",
        }

    title = LEAGUE_META.get(league.lower(), {}).get("label", league.upper())
    return {
        "available": True,
        "kind": "matches",
        "title": title,
        "items": items,
    }


async def build_schedule(game_id: str, league: str = "nba") -> dict:
    league = (league or "nba").lower()
    if league_model(league) == "racing":
        scoreboard = await fetch_racing_scoreboard(league)
        event = find_event(scoreboard, game_id)
        if not event:
            return {
                "available": False,
                "kind": "f1",
                "title": "Race Weekend",
                "items": [],
                "text": f"Race event '{game_id}' not found.",
            }
        return _build_f1_schedule(event)

    scoreboard = await _fetch_team_scoreboard(league)
    return _build_team_schedule(scoreboard, game_id, league)
