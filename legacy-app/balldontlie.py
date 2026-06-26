"""Inmarket sports cockpit — Ball Don't Lie NBA stats API client. Free tier works without a key; set BALLDONTLIE_API_KEY for higher limits."""
import os
import httpx

_BASE = "https://api.balldontlie.io/v1"
_KEY = os.environ.get("BALLDONTLIE_API_KEY", "")


def _headers() -> dict:
    return {"Authorization": _KEY} if _KEY else {}


async def search_player(name: str) -> dict | None:
    async with httpx.AsyncClient(timeout=10.0) as c:
        r = await c.get(
            f"{_BASE}/players",
            params={"search": name, "per_page": 5},
            headers=_headers(),
        )
        if r.status_code in (401, 403):
            return None
        r.raise_for_status()
        players = r.json().get("data", [])
    if not players:
        return None
    q = name.lower()
    for p in players:
        if q in (p.get("last_name") or "").lower():
            return p
    return players[0]


async def season_averages(player_id: int) -> dict | None:
    """Try current season first, fall back to prior season."""
    async with httpx.AsyncClient(timeout=10.0) as c:
        for season in (2025, 2024):
            r = await c.get(
                f"{_BASE}/season_averages",
                params={"season": season, "player_ids[]": player_id},
                headers=_headers(),
            )
            if r.status_code in (401, 403, 404):
                return None
            r.raise_for_status()
            data = r.json().get("data", [])
            if data:
                return data[0]
    return None
