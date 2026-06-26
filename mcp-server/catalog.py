"""Inmarket sports cockpit — Shared game catalog — localized seed + ESPN scoreboard sync."""

import time

import httpx

ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports"

LEAGUE_META = {
    "nba": {"label": "NBA", "path": "basketball/nba", "model": "team"},
    "nfl": {"label": "NFL", "path": "football/nfl", "model": "team"},
    "mlb": {"label": "MLB", "path": "baseball/mlb", "model": "team"},
    "fifa": {"label": "FIFA World Cup", "path": "soccer/fifa.world", "model": "team"},
    "f1": {"label": "Formula 1", "path": "racing/f1", "model": "racing"},
}

# Venue/coordinate enrichment + offline fallback when ESPN scoreboard is empty.
VENUE_SEED = [
    {
        "id": "401873344",
        "league": "nba",
        "title": "Knicks @ Cavaliers",
        "subtitle": "NBA Eastern Conference Finals — 2026-05-25",
        "final": "NY 130, CLE 93",
        "venue": "Rocket Mortgage FieldHouse",
        "latitude": 41.4965,
        "longitude": -81.6882,
        "status": "Final",
    },
    {
        "id": "401873200",
        "league": "nba",
        "title": "Thunder @ Spurs",
        "subtitle": "NBA Western Conference Finals — 2026-05-24",
        "final": "OKC 82, SA 103",
        "venue": "Frost Bank Center",
        "latitude": 29.4270,
        "longitude": -98.4375,
        "status": "Final",
    },
    {
        "id": "401671617",
        "league": "nfl",
        "title": "Chiefs @ Ravens",
        "subtitle": "NFL Conference Championship",
        "venue": "M&T Bank Stadium",
        "latitude": 39.2780,
        "longitude": -76.6227,
        "status": "Scheduled",
    },
    {
        "id": "401671618",
        "league": "nfl",
        "title": "Lions @ 49ers",
        "subtitle": "NFL Conference Championship",
        "venue": "Levi's Stadium",
        "latitude": 37.4030,
        "longitude": -121.9697,
        "status": "Scheduled",
    },
    {
        "id": "401695911",
        "league": "mlb",
        "title": "Yankees @ Dodgers",
        "subtitle": "MLB Featured Matchup",
        "venue": "Dodger Stadium",
        "latitude": 34.0739,
        "longitude": -118.2400,
        "status": "Scheduled",
    },
    {
        "id": "600057436",
        "league": "f1",
        "model": "racing",
        "title": "Lenovo Austrian GP",
        "subtitle": "Formula 1 — Red Bull Ring",
        "venue": "Red Bull Ring",
        "latitude": 47.2197,
        "longitude": 14.7647,
        "status": "Scheduled",
    },
    {
        "id": "600052052",
        "league": "f1",
        "model": "racing",
        "title": "Tag Heuer Monaco GP",
        "subtitle": "Formula 1 — Circuit de Monaco",
        "venue": "Circuit de Monaco",
        "latitude": 43.7347,
        "longitude": 7.4206,
        "status": "Final",
    },
]

# ESPN often omits lat/lon for soccer venues — map known stadium names to coordinates.
VENUE_COORDINATES: dict[str, tuple[float, float]] = {
    # FIFA World Cup 2026 host venues
    "bc place": (49.2768, -123.1119),
    "bmo field": (43.6332, -79.4186),
    "estadio akron": (20.6817, -103.4614),
    "gillette stadium": (42.0909, -71.2643),
    "lumen field": (47.5952, -122.3316),
    "nrg stadium": (29.6847, -95.4107),
    "sofi stadium": (33.9535, -118.3390),
    "mercedes-benz stadium": (33.7553, -84.4006),
    "at&t stadium": (32.7473, -97.0945),
    "metlife stadium": (40.8128, -74.0742),
    "hard rock stadium": (25.9580, -80.2389),
    "levi's stadium": (37.4030, -121.9697),
    "arrowhead stadium": (39.0489, -94.4839),
    "lincoln financial field": (39.9008, -75.1675),
    # Seed venues (NBA / NFL / MLB / F1)
    "rocket mortgage fieldhouse": (41.4965, -81.6882),
    "frost bank center": (29.4270, -98.4375),
    "m&t bank stadium": (39.2780, -76.6227),
    "dodger stadium": (34.0739, -118.2400),
    "red bull ring": (47.2197, 14.7647),
    "circuit de monaco": (43.7347, 7.4206),
}

GAMES = VENUE_SEED  # backwards-compatible alias for seed lookups

_SEED_BY_ID: dict[str, dict] = {str(g["id"]): g for g in VENUE_SEED}

DEFAULT_GAME_ID = None

_scoreboard_cache: dict[str, tuple[float, list[dict]]] = {}
_SCOREBOARD_TTL = 60.0

_STATUS_RANK = {
    "in": 0,
    "pre": 1,
    "post": 3,
}


def espn_path(league: str) -> str:
    meta = LEAGUE_META.get(league.lower())
    if not meta:
        return "basketball/nba"
    return meta["path"]


def league_model(league: str) -> str:
    return LEAGUE_META.get(league.lower(), {}).get("model", "team")


def get(game_id: str) -> dict | None:
    return _SEED_BY_ID.get(str(game_id))


def _normalize_venue_key(venue: str) -> str:
    return " ".join(venue.lower().split())


def _lookup_venue_coordinates(venue: str | None) -> tuple[float, float] | None:
    if not venue:
        return None
    return VENUE_COORDINATES.get(_normalize_venue_key(venue))


def _resolve_coordinates(
    venue: str | None,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
    seed: dict | None = None,
) -> tuple[float | None, float | None]:
    lat = latitude if latitude is not None else (seed or {}).get("latitude")
    lon = longitude if longitude is not None else (seed or {}).get("longitude")
    if lat is not None and lon is not None:
        return lat, lon
    coords = _lookup_venue_coordinates(venue)
    if coords:
        return lat if lat is not None else coords[0], lon if lon is not None else coords[1]
    return lat, lon


def _fill_venue_coordinates(game: dict) -> dict:
    lat, lon = _resolve_coordinates(
        game.get("venue"),
        latitude=game.get("latitude"),
        longitude=game.get("longitude"),
    )
    if lat is None and lon is None:
        return game
    return {**game, "latitude": lat, "longitude": lon}


def _status_rank(game: dict) -> int:
    state = (game.get("status_state") or "").lower()
    if state in _STATUS_RANK:
        return _STATUS_RANK[state]
    status = (game.get("status") or "").lower()
    if any(k in status for k in ("progress", "half", "live", "1st", "2nd")):
        return 0
    if any(k in status for k in ("scheduled", "pre-game", "pregame")):
        return 2
    if any(k in status for k in ("final", "full time", "ft")):
        return 4
    return 3


def _sort_games(games: list[dict]) -> list[dict]:
    return sorted(games, key=lambda g: (_status_rank(g), g.get("start_time") or "", g.get("title") or ""))


def _enrich_from_seed(rows: list[dict]) -> list[dict]:
    enriched: list[dict] = []
    for row in rows:
        seed = _SEED_BY_ID.get(str(row.get("id")))
        if not seed:
            enriched.append(row)
            continue
        merged = {**seed, **{k: v for k, v in row.items() if v is not None}}
        if row.get("latitude") is None:
            merged["latitude"] = seed.get("latitude")
        if row.get("longitude") is None:
            merged["longitude"] = seed.get("longitude")
        enriched.append(merged)
    return enriched


def _pick_default_game(games: list[dict]) -> str | None:
    if not games:
        return None
    for game in _sort_games(games):
        if _status_rank(game) == 0:
            return game["id"]
    return _sort_games(games)[0]["id"]


def _pick_active_competition(event: dict) -> dict | None:
    comps = event.get("competitions") or []
    if not comps:
        return None
    for comp in comps:
        state = ((comp.get("status") or {}).get("type") or {}).get("state")
        if state == "in":
            return comp
    for comp in reversed(comps):
        if comp.get("recent"):
            return comp
    return comps[-1]


def _parse_racing_scoreboard_event(event: dict, league: str) -> dict | None:
    event_id = event.get("id")
    if not event_id:
        return None

    comp = _pick_active_competition(event) or (event.get("competitions") or [{}])[0]
    venue_info = comp.get("venue") or {}
    address = venue_info.get("address") or {}
    status = (comp.get("status") or {}).get("type") or {}
    status_desc = status.get("description") or status.get("shortDetail") or "Scheduled"

    competitors = sorted(comp.get("competitors") or [], key=lambda c: c.get("order") or 999)
    leader = None
    leader_team = None
    if competitors:
        leader_ath = (competitors[0].get("athlete") or {})
        leader = leader_ath.get("displayName") or leader_ath.get("fullName")
        leader_team = (competitors[0].get("vehicle") or {}).get("manufacturer")

    seed = get(str(event_id))
    venue = (
        venue_info.get("fullName")
        or (seed or {}).get("venue")
        or address.get("city")
        or "Circuit TBD"
    )
    latitude, longitude = _resolve_coordinates(
        venue,
        latitude=address.get("latitude"),
        longitude=address.get("longitude"),
        seed=seed,
    )

    session_type = (comp.get("type") or {}).get("abbreviation") or "Session"

    return {
        "id": str(event_id),
        "league": league,
        "model": "racing",
        "title": event.get("shortName") or event.get("name") or f"Event {event_id}",
        "subtitle": f"{session_type} · {status_desc}",
        "venue": venue,
        "latitude": latitude,
        "longitude": longitude,
        "status": status_desc,
        "status_state": status.get("state"),
        "start_time": event.get("date"),
        "competition_id": str(comp.get("id", "")),
        "session_type": session_type,
        "leader": leader,
        "leader_team": leader_team,
    }


def _parse_team_scoreboard_event(event: dict, league: str) -> dict | None:
    event_id = event.get("id")
    if not event_id:
        return None
    comp = (event.get("competitions") or [{}])[0]
    venue_info = comp.get("venue") or {}
    address = venue_info.get("address") or {}
    status = (comp.get("status") or {}).get("type") or {}
    competitors = comp.get("competitors") or []
    if len(competitors) >= 2:
        away = next((c for c in competitors if c.get("homeAway") == "away"), competitors[0])
        home = next((c for c in competitors if c.get("homeAway") == "home"), competitors[1])
        away_name = (away.get("team") or {}).get("abbreviation", "AWY")
        home_name = (home.get("team") or {}).get("abbreviation", "HME")
        title = f"{away_name} @ {home_name}"
    else:
        title = event.get("shortName") or event.get("name") or f"Event {event_id}"

    venue = venue_info.get("fullName") or address.get("city") or "Venue TBD"
    seed = get(str(event_id))
    latitude, longitude = _resolve_coordinates(
        venue,
        latitude=address.get("latitude"),
        longitude=address.get("longitude"),
        seed=seed,
    )

    return {
        "id": str(event_id),
        "league": league,
        "model": "team",
        "title": title,
        "subtitle": event.get("name") or LEAGUE_META.get(league, {}).get("label", league.upper()),
        "venue": venue,
        "latitude": latitude,
        "longitude": longitude,
        "status": status.get("description") or status.get("name") or "Scheduled",
        "status_state": status.get("state"),
        "start_time": event.get("date"),
    }


def _parse_scoreboard_event(event: dict, league: str) -> dict | None:
    if league_model(league) == "racing":
        return _parse_racing_scoreboard_event(event, league)
    return _parse_team_scoreboard_event(event, league)


async def fetch_scoreboard(league: str) -> list[dict]:
    now = time.time()
    cached = _scoreboard_cache.get(league)
    if cached and now - cached[0] < _SCOREBOARD_TTL:
        return cached[1]

    meta = LEAGUE_META.get(league)
    if not meta:
        return []

    url = f"{ESPN_BASE}/{meta['path']}/scoreboard"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(url)
            r.raise_for_status()
            data = r.json()
    except Exception:
        return []

    parsed = []
    for event in data.get("events") or []:
        row = _parse_scoreboard_event(event, league)
        if row:
            parsed.append(row)

    _scoreboard_cache[league] = (now, parsed)
    return parsed


def _merge_games(*sources: list[dict]) -> list[dict]:
    by_id: dict[str, dict] = {}
    for source in sources:
        for game in source:
            gid = game.get("id")
            if not gid:
                continue
            existing = by_id.get(gid)
            if existing:
                by_id[gid] = {**existing, **{k: v for k, v in game.items() if v is not None}}
            else:
                by_id[gid] = game
    return _sort_games(list(by_id.values()))


async def build_directory(enrich_live: bool = True) -> dict:
    """Aggregate live ESPN scoreboard events for /api/games and MCP list_game_catalog."""
    games: list[dict] = []

    if enrich_live:
        for league in LEAGUE_META:
            live_rows = await fetch_scoreboard(league)
            if live_rows:
                games.extend(_enrich_from_seed(live_rows))
            else:
                games.extend(g for g in VENUE_SEED if (g.get("league") or "").lower() == league)
    else:
        games = list(VENUE_SEED)

    games = _sort_games([_fill_venue_coordinates(g) for g in games])

    leagues = []
    by_league: dict[str, list[dict]] = {}
    for league_id, meta in LEAGUE_META.items():
        league_games = _sort_games([g for g in games if (g.get("league") or "").lower() == league_id])
        if league_games:
            live_count = sum(1 for g in league_games if _status_rank(g) == 0)
            leagues.append({
                "id": league_id,
                "label": meta["label"],
                "count": len(league_games),
                "live_count": live_count,
            })
            by_league[league_id] = league_games

    leagues.sort(key=lambda l: (-l.get("live_count", 0), l["label"]))

    # Include any game whose league is not in LEAGUE_META
    for g in games:
        lid = (g.get("league") or "nba").lower()
        if lid not in by_league:
            by_league.setdefault(lid, []).append(g)
            if not any(l["id"] == lid for l in leagues):
                leagues.append({
                    "id": lid,
                    "label": lid.upper(),
                    "count": len(by_league[lid]),
                    "live_count": 0,
                })

    default = _pick_default_game(games)

    return {
        "status": "ready" if games else "empty",
        "games": games,
        "leagues": leagues,
        "by_league": by_league,
        "default": default,
        "count": len(games),
    }
