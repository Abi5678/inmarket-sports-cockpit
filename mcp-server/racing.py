"""Inmarket sports cockpit — F1 / racing data helpers — ESPN scoreboard based."""

import re
import time

import httpx

from catalog import ESPN_BASE, espn_path

_scoreboard_cache: dict[str, tuple[float, dict]] = {}
_TTL = 60.0

# Bare P12 = grid/finish POSITION, not a session name. FP4/FP5 do not exist on a normal weekend.
_POSITION_ONLY = re.compile(r"^P\d+$", re.I)
_INVALID_EXTRA_PRACTICE = re.compile(r"^(?:FP|OSB|PRACTICE\s*)?[45]$", re.I)

_SESSION_ALIASES: dict[str, tuple[str, ...]] = {
    "FP1": ("FP1", "FREE PRACTICE 1", "PRACTICE 1", "PRACTICE1"),
    "FP2": ("FP2", "FREE PRACTICE 2", "PRACTICE 2", "PRACTICE2"),
    "FP3": ("FP3", "FREE PRACTICE 3", "PRACTICE 3", "PRACTICE3"),
    "QUAL": ("QUAL", "QUALIFYING", "QUALI", "Q"),
    "SQ": ("SQ", "SPRINT QUALIFYING", "SPRINT QUAL", "SPRINTQUALIFYING"),
    "SPRINT": ("SPRINT",),
    "RACE": ("RACE", "GRAND PRIX", "GRANDPRIX", "GP"),
}


def resolve_session_query(session: str | None) -> tuple[str | None, str | None]:
    """Normalize session names from voice/text; reject position-only tokens like P4."""
    if not session:
        return None, None

    raw = session.strip()
    if not raw:
        return None, None

    compact = re.sub(r"\s+", "", raw.upper())
    # Voice ASR often writes FP as OSB (e.g. Arabic أو اس بي)
    compact = compact.replace("OSB", "FP")

    if _POSITION_ONLY.match(compact):
        return None, None

    if _INVALID_EXTRA_PRACTICE.match(compact) or compact in {"FP4", "FP5", "PRACTICE4", "PRACTICE5"}:
        return None, (
            "F1 weekends have FP1–FP3 only (plus Sprint sessions on sprint weekends)—no FP4 or FP5. "
            "Using the latest available session."
        )

    for canonical, aliases in _SESSION_ALIASES.items():
        if compact in {a.replace(" ", "") for a in aliases}:
            return canonical, None

    return raw, None


async def fetch_racing_scoreboard(league: str = "f1") -> dict:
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


def find_event(scoreboard: dict, event_id: str) -> dict | None:
    for event in scoreboard.get("events") or []:
        if str(event.get("id")) == str(event_id):
            return event
    return None


def _competitor_count(comp: dict) -> int:
    return len(comp.get("competitors") or [])


def _comp_state(comp: dict) -> str:
    return ((comp.get("status") or {}).get("type") or {}).get("state") or ""


def pick_active_competition(event: dict) -> dict | None:
    comps = event.get("competitions") or []
    if not comps:
        return None

    for comp in comps:
        if _comp_state(comp) == "in" and _competitor_count(comp) > 0:
            return comp

    with_grid = [c for c in comps if _competitor_count(c) > 0]
    if with_grid:
        for comp in reversed(with_grid):
            if comp.get("recent"):
                return comp
        for comp in reversed(with_grid):
            if _comp_state(comp) == "post":
                return comp
        return with_grid[-1]

    for comp in comps:
        if _comp_state(comp) == "in":
            return comp
    for comp in reversed(comps):
        if comp.get("recent"):
            return comp
    return comps[-1]


def find_competition_by_session(
    event: dict, session: str | None
) -> tuple[dict | None, str | None]:
    comps = event.get("competitions") or []
    if not comps:
        return None, None

    session_filter, note = resolve_session_query(session)
    if not session_filter:
        return pick_active_competition(event), note

    q = session_filter.upper().strip()
    compact = re.sub(r"\s+", "", q)

    # Prefer exact abbreviation matches (avoids P3 matching FP3 via substring).
    for comp in comps:
        abbr = ((comp.get("type") or {}).get("abbreviation") or "").upper()
        if compact == abbr or q == abbr:
            return comp, note

    for comp in comps:
        typ = comp.get("type") or {}
        abbr = (typ.get("abbreviation") or "").upper()
        text = (typ.get("text") or "").upper()
        if q in abbr or q in text or compact in abbr.replace(" ", ""):
            return comp, note

    return pick_active_competition(event), note


def _driver_abbr(name: str) -> str:
    parts = (name or "").split()
    if len(parts) >= 2:
        return f"{parts[0][0]}.{parts[-1][:3]}".upper()
    return (name or "—")[:4].upper()


# ESPN's free F1 feed exposes no constructor/vehicle data, so map confirmed
# full-time drivers to their team. Unmapped entries (one-off FP1 rookies,
# Audi/Cadillac which the F1 logo CDN doesn't host yet) fall back to the flag.
_F1_LOGO_BASE = "https://media.formula1.com/content/dam/fom-website/teams"

# constructor -> (cdn year folder, logo slug, accent color)
_CONSTRUCTORS: dict[str, tuple[str, str, str]] = {
    "Mercedes": ("2024", "mercedes", "#27F4D2"),
    "McLaren": ("2024", "mclaren", "#FF8000"),
    "Ferrari": ("2024", "ferrari", "#E8002D"),
    "Red Bull Racing": ("2025", "red-bull-racing", "#3671C6"),
    "Aston Martin": ("2024", "aston-martin", "#229971"),
    "Alpine": ("2024", "alpine", "#0093CC"),
    "Williams": ("2024", "williams", "#64C4FF"),
    "Haas": ("2024", "haas-f1-team", "#B6BABD"),
    "Racing Bulls": ("2025", "racing-bulls", "#6692FF"),
    "Kick Sauber": ("2025", "kick-sauber", "#52E252"),
}

_DRIVER_CONSTRUCTOR: dict[str, str] = {
    "Kimi Antonelli": "Mercedes",
    "George Russell": "Mercedes",
    "Lando Norris": "McLaren",
    "Oscar Piastri": "McLaren",
    "Lewis Hamilton": "Ferrari",
    "Charles Leclerc": "Ferrari",
    "Max Verstappen": "Red Bull Racing",
    "Fernando Alonso": "Aston Martin",
    "Lance Stroll": "Aston Martin",
    "Pierre Gasly": "Alpine",
    "Franco Colapinto": "Alpine",
    "Alexander Albon": "Williams",
    "Carlos Sainz": "Williams",
    "Oliver Bearman": "Haas",
    "Esteban Ocon": "Haas",
    "Isack Hadjar": "Racing Bulls",
    "Liam Lawson": "Racing Bulls",
    "Nico Hülkenberg": "Kick Sauber",
    "Nico Hulkenberg": "Kick Sauber",
    "Gabriel Bortoleto": "Kick Sauber",
}


def _constructor_info(driver_name: str) -> tuple[str | None, str | None, str | None]:
    """Return (constructor_name, logo_url, accent_color) for a driver, if known."""
    constructor = _DRIVER_CONSTRUCTOR.get((driver_name or "").strip())
    if not constructor:
        return None, None, None
    year, slug, color = _CONSTRUCTORS[constructor]
    return constructor, f"{_F1_LOGO_BASE}/{year}/{slug}-logo.png", color


def _parse_competitor(competitor: dict) -> dict:
    athlete = competitor.get("athlete") or {}
    vehicle = competitor.get("vehicle") or {}
    stats = competitor.get("statistics") or []
    time_val = None
    if stats and isinstance(stats[0], dict):
        time_val = stats[0].get("displayValue")
    name = athlete.get("displayName") or athlete.get("fullName")
    constructor, constructor_logo_url, team_color = _constructor_info(name or "")
    return {
        "position": competitor.get("order"),
        "name": name,
        "abbreviation": _driver_abbr(athlete.get("displayName") or ""),
        "team": vehicle.get("manufacturer") or constructor,
        "team_color": team_color,
        "time": time_val,
        "logo_url": (athlete.get("flag") or {}).get("href"),
        "constructor_logo_url": constructor_logo_url,
    }


def format_race_state(event: dict, competition: dict) -> dict:
    session = (competition.get("type") or {}).get("abbreviation") or "Session"
    status = (competition.get("status") or {}).get("type") or {}
    status_desc = status.get("description") or status.get("shortDetail") or "Scheduled"
    competitors = sorted(
        competition.get("competitors") or [],
        key=lambda c: c.get("order") or 999,
    )
    podium = [_parse_competitor(c) for c in competitors[:3]]
    leader = podium[0] if podium else None
    return {
        "model": "racing",
        "event_name": event.get("shortName") or event.get("name"),
        "session": session,
        "status": status_desc,
        "competition_id": str(competition.get("id", "")),
        "leader": leader,
        "podium": podium,
    }


def format_race_state_text(state: dict) -> str:
    lines = [
        f"Race: {state.get('event_name')}",
        f"Session: {state.get('session')} — {state.get('status')}",
    ]
    for entry in state.get("podium") or []:
        team = f" ({entry['team']})" if entry.get("team") else ""
        lap_time = f" — {entry['time']}" if entry.get("time") else ""
        lines.append(f"P{entry['position']}: {entry['name']}{team}{lap_time}")
    return "\n".join(lines)


def format_session_results_text(event: dict, competition: dict) -> str:
    session = (competition.get("type") or {}).get("abbreviation") or "Session"
    status = (competition.get("status") or {}).get("type", {}).get("description", "")
    lines = [f"{event.get('shortName')} — {session} ({status})", ""]
    competitors = sorted(
        competition.get("competitors") or [],
        key=lambda c: c.get("order") or 999,
    )
    for competitor in competitors:
        entry = _parse_competitor(competitor)
        team = f" ({entry['team']})" if entry.get("team") else ""
        lap_time = f" — {entry['time']}" if entry.get("time") else ""
        lines.append(f"P{entry['position']}: {entry['name']}{team}{lap_time}")
    return "\n".join(lines)


def _driver_match_score(names: list[str], q: str) -> int:
    if not q:
        return 0
    best = 0
    for raw in names:
        name = (raw or "").lower()
        short = name
        if name == q or short == q:
            return 100
        parts = name.split()
        last = parts[-1] if parts else ""
        first = parts[0] if parts else ""
        if last == q:
            best = max(best, 90)
        if first == q:
            best = max(best, 85)
        if name.startswith(q):
            best = max(best, 70)
        if q in name or q in short:
            best = max(best, 50)
        q_parts = q.split()
        if len(q_parts) > 1 and all(p in name for p in q_parts):
            best = max(best, 80)
    return best


def find_driver(competition: dict, driver_name: str) -> dict | None:
    q = driver_name.lower().strip()
    if not q:
        return None

    best = None
    best_score = 0
    for competitor in competition.get("competitors") or []:
        athlete = competitor.get("athlete") or {}
        names = [
            athlete.get("displayName", ""),
            athlete.get("fullName", ""),
            athlete.get("shortName", ""),
        ]
        score = _driver_match_score(names, q)
        if score > best_score:
            best_score = score
            best = _parse_competitor(competitor)

    if best_score > 0:
        return best
    return None


def _competitions_with_grid(event: dict) -> list[dict]:
    return [c for c in (event.get("competitions") or []) if _competitor_count(c) > 0]


def find_driver_in_event(
    event: dict,
    driver_name: str,
    *,
    session: str | None = None,
) -> tuple[dict | None, dict | None, str | None]:
    """Return (driver, competition, note) searching across the race weekend."""
    session_filter, note = resolve_session_query(session)
    if session_filter:
        competition, session_note = find_competition_by_session(event, session)
        if session_note:
            note = session_note
        if competition:
            driver = find_driver(competition, driver_name)
            if driver:
                return driver, competition, note
        return None, competition, note

    primary = pick_active_competition(event)
    if primary:
        driver = find_driver(primary, driver_name)
        if driver:
            return driver, primary, note

    for competition in reversed(_competitions_with_grid(event)):
        if primary and competition.get("id") == primary.get("id"):
            continue
        driver = find_driver(competition, driver_name)
        if driver:
            session_label = (competition.get("type") or {}).get("abbreviation") or "Session"
            fallback_note = f"From {session_label} (latest session with results)."
            return driver, competition, note or fallback_note

    return None, primary, note


def format_driver_result_text(
    event: dict, competition: dict, driver: dict, preamble: str | None = None
) -> str:
    session = (competition.get("type") or {}).get("abbreviation") or "Session"
    status = (competition.get("status") or {}).get("type", {}).get("description", "")
    team = f" ({driver['team']})" if driver.get("team") else ""
    lap_time = f", time: {driver['time']}" if driver.get("time") else ""
    pos = driver["position"]
    lines = []
    if preamble:
        lines.append(preamble)
    lines.append(
        f"{driver['name']}{team} finished P{pos} in {session} "
        f"({status}) at {event.get('shortName')}{lap_time}."
    )
    if preamble:
        lines.append(
            f"P{pos} is {pos}{'th' if pos not in (1, 2, 3) else {1: 'st', 2: 'nd', 3: 'rd'}[pos]} place — not a practice session."
        )
    return "\n".join(lines)


async def get_race_state_data(event_id: str, league: str = "f1") -> dict:
    scoreboard = await fetch_racing_scoreboard(league)
    event = find_event(scoreboard, event_id)
    if not event:
        raise ValueError(f"Race event {event_id} not found")
    competition = pick_active_competition(event)
    if not competition:
        raise ValueError("No sessions found for this race weekend")
    return format_race_state(event, competition)


def build_racing_commentary(event: dict, count: int = 8) -> dict:
    """Build a session timeline feed for F1 when play-by-play is unavailable."""
    lines: list[str] = []
    active = pick_active_competition(event)

    if active:
        session = (active.get("type") or {}).get("abbreviation") or "Session"
        status = (active.get("status") or {}).get("type", {}).get("description", "Live")
        lines.append(f"[Live] {session}: {status}")
        for competitor in sorted(active.get("competitors") or [], key=lambda c: c.get("order") or 999)[:3]:
            athlete = (competitor.get("athlete") or {})
            name = athlete.get("displayName") or athlete.get("fullName") or "Driver"
            lines.append(f"  P{competitor.get('order')}: {name}")

    for competition in event.get("competitions") or []:
        if competition is active:
            continue
        session = (competition.get("type") or {}).get("abbreviation") or "Session"
        status = (competition.get("status") or {}).get("type", {}).get("description", "")
        if not status or status == "Scheduled":
            continue
        competitors = sorted(competition.get("competitors") or [], key=lambda c: c.get("order") or 999)
        if competitors:
            athlete = (competitors[0].get("athlete") or {})
            leader = athlete.get("displayName") or athlete.get("fullName") or "—"
            lines.append(f"{session} ({status}): P1 {leader}")

    if not lines:
        return {
            "available": False,
            "text": "Session updates will appear as the race weekend progresses.",
            "lines": [],
        }

    trimmed = lines[-count:]
    return {
        "available": True,
        "text": "\n".join(trimmed),
        "lines": trimmed,
    }


async def fetch_racing_commentary(event_id: str, league: str = "f1", count: int = 8) -> dict:
    scoreboard = await fetch_racing_scoreboard(league)
    event = find_event(scoreboard, event_id)
    if not event:
        return {"available": False, "text": "Race weekend not found.", "lines": []}
    return build_racing_commentary(event, count=count)
