"""Inmarket sports cockpit — ESPN summary fetcher + normalizer. One in-process cache per game_id, 60s TTL."""
import time
import httpx

BASE = "https://site.api.espn.com/apis/site/v2/sports"
LEAGUE_PATHS = {"nba": "basketball/nba"}

_cache: dict[str, tuple[float, dict]] = {}
_TTL = 60.0


async def fetch_summary(game_id: str, league: str = "nba") -> dict:
    now = time.time()
    cached = _cache.get(game_id)
    if cached and now - cached[0] < _TTL:
        return cached[1]
    path = LEAGUE_PATHS[league]
    url = f"{BASE}/{path}/summary"
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(url, params={"event": game_id})
        r.raise_for_status()
        data = r.json()
    _cache[game_id] = (now, data)
    return data


def _competitors(summary: dict) -> list[dict]:
    comp = summary.get("header", {}).get("competitions", [{}])[0]
    return comp.get("competitors", [])


def game_state(summary: dict) -> dict:
    comp = summary.get("header", {}).get("competitions", [{}])[0]
    status = comp.get("status", {})
    teams = []
    for c in _competitors(summary):
        t = c.get("team", {})
        teams.append({
            "abbreviation": t.get("abbreviation"),
            "name": t.get("displayName"),
            "score": c.get("score"),
            "homeAway": c.get("homeAway"),
            "winner": c.get("winner"),
            "linescores": [q.get("displayValue") for q in c.get("linescores", [])],
        })
    return {
        "status": status.get("type", {}).get("description"),
        "period": status.get("period"),
        "clock": status.get("displayClock"),
        "teams": teams,
    }


def recent_plays(summary: dict, count: int = 15) -> list[dict]:
    plays = summary.get("plays", []) or []
    out = []
    for p in plays[-count:]:
        out.append({
            "period": p.get("period", {}).get("number"),
            "clock": p.get("clock", {}).get("displayValue"),
            "text": p.get("text"),
            "score": f"{p.get('awayScore', '')}-{p.get('homeScore', '')}",
            "scoring": p.get("scoringPlay", False),
        })
    return out


def _athlete_stats(athlete: dict, stat_keys: list[str]) -> dict:
    stats = athlete.get("stats", []) or []
    return {k: (stats[i] if i < len(stats) else None) for i, k in enumerate(stat_keys)}


def _match_score(name: str, short: str, q: str) -> int:
    if not q:
        return 0
    if name == q or short == q:
        return 100
    parts = name.split()
    last = parts[-1] if parts else ""
    if last == q:
        return 90
    if name.startswith(q):
        return 70
    if q in name or q in short:
        return 50
    return 0


def _minutes_value(stats: dict) -> float:
    raw = stats.get("minutes")
    if raw in (None, "", "-"):
        return 0.0
    try:
        return float(str(raw).split(":")[0])
    except (TypeError, ValueError):
        return 0.0


def player_line(summary: dict, query: str) -> dict | None:
    q = query.lower().strip()
    box = summary.get("boxscore", {}).get("players", [])
    best = None
    best_score = 0
    best_minutes = -1.0
    for team_block in box:
        team = team_block.get("team", {}).get("displayName")
        for stat_group in team_block.get("statistics", []):
            keys = stat_group.get("keys") or []
            for a in stat_group.get("athletes", []):
                ath = a.get("athlete", {}) or {}
                name = (ath.get("displayName") or "").lower()
                short = (ath.get("shortName") or "").lower()
                score = _match_score(name, short, q)
                if score <= 0:
                    continue
                stats = _athlete_stats(a, keys)
                minutes = _minutes_value(stats)
                if score > best_score or (score == best_score and minutes > best_minutes):
                    best_score = score
                    best_minutes = minutes
                    best = {
                        "name": ath.get("displayName"),
                        "team": team,
                        "position": ath.get("position", {}).get("abbreviation") if ath.get("position") else None,
                        "starter": a.get("starter"),
                        "didNotPlay": a.get("didNotPlay"),
                        "stats": stats,
                    }
    return best


def top_performers(summary: dict, stat: str = "points", n: int = 3) -> list[dict]:
    """Top N players by a stat key. NBA stat order (from ESPN labels):
    MIN, PTS, FG, 3PT, FT, REB, AST, TO, STL, BLK, OREB, DREB, PF, +/-."""
    stat_map = {
        "minutes": 0, "points": 1, "fg": 2, "threes": 3, "ft": 4,
        "rebounds": 5, "assists": 6, "turnovers": 7, "steals": 8, "blocks": 9,
        "oreb": 10, "dreb": 11, "fouls": 12, "plusminus": 13,
    }
    idx = stat_map.get(stat.lower(), 1)
    rows = []
    box = summary.get("boxscore", {}).get("players", [])
    for team_block in box:
        team_abbr = team_block.get("team", {}).get("abbreviation")
        for stat_group in team_block.get("statistics", []):
            for a in stat_group.get("athletes", []):
                if a.get("didNotPlay"):
                    continue
                stats = a.get("stats", []) or []
                if idx >= len(stats):
                    continue
                raw = stats[idx]
                try:
                    val = float(raw) if raw not in (None, "", "-") else None
                except (TypeError, ValueError):
                    val = None
                if val is None:
                    continue
                rows.append({
                    "name": a.get("athlete", {}).get("displayName"),
                    "team": team_abbr,
                    "value": val,
                    "raw": raw,
                })
    rows.sort(key=lambda r: r["value"], reverse=True)
    return rows[:n]


def leaders(summary: dict) -> list[dict]:
    out = []
    for block in summary.get("leaders", []) or []:
        team_abbr = block.get("team", {}).get("abbreviation")
        for cat in block.get("leaders", []) or []:
            name = cat.get("name")
            for ldr in cat.get("leaders", []) or []:
                out.append({
                    "team": team_abbr,
                    "category": name,
                    "player": ldr.get("athlete", {}).get("displayName"),
                    "display": ldr.get("displayValue"),
                })
    return out
