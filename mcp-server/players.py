"""Inmarket sports cockpit — Player search across ESPN summaries + athlete profiles."""

from __future__ import annotations

import httpx

from catalog import espn_path

ESPN_COMMON = "https://site.api.espn.com/apis/common/v3/sports"
ESPN_SITE = "https://site.api.espn.com/apis/site/v2/sports"

_ATHLETE_SPORT = {
    "nba": "basketball/nba",
    "nfl": "football/nfl",
    "mlb": "baseball/mlb",
    "fifa": "soccer",
}

_HEADSHOT_SLUG = {
    "nba": "nba",
    "nfl": "nfl",
    "mlb": "mlb",
}


def _image_href(value) -> str | None:
    if isinstance(value, dict):
        return value.get("href")
    if isinstance(value, str) and value.startswith("http"):
        return value
    return None


def _pick_logo_url(logos: list) -> str | None:
    for entry in logos or []:
        rel = entry.get("rel") or []
        if "default" in rel and entry.get("href"):
            return entry["href"]
    for entry in logos or []:
        if entry.get("href"):
            return entry["href"]
    return None


def _match_score(name: str, short: str, q: str) -> int:
    if not q:
        return 0
    if name == q or short == q:
        return 100
    parts = name.split()
    last = parts[-1] if parts else ""
    first = parts[0] if parts else ""
    if last == q:
        return 90
    if first == q:
        return 85
    if name.startswith(q):
        return 70
    if q in name or q in short:
        return 50
    # Token match for multi-word queries (e.g. "ousmane dembele")
    q_parts = q.split()
    if len(q_parts) > 1 and all(p in name for p in q_parts):
        return 80
    return 0


def _boxscore_player_rows(summary: dict) -> list[dict]:
    rows: list[dict] = []
    for team_block in summary.get("boxscore", {}).get("players", []) or []:
        team = (team_block.get("team") or {}).get("displayName")
        for stat_group in team_block.get("statistics", []) or []:
            keys = stat_group.get("keys") or []
            for athlete_row in stat_group.get("athletes", []) or []:
                if athlete_row.get("didNotPlay"):
                    continue
                athlete = athlete_row.get("athlete", {}) or {}
                stats = athlete_row.get("stats", []) or []
                stat_dict = {
                    k: (stats[i] if i < len(stats) else None)
                    for i, k in enumerate(keys)
                }
                rows.append({
                    "athlete_id": athlete.get("id"),
                    "name": athlete.get("displayName"),
                    "short_name": athlete.get("shortName") or "",
                    "team": team,
                    "position": (athlete.get("position") or {}).get("abbreviation"),
                    "game_stats": stat_dict,
                    "starter": athlete_row.get("starter"),
                    "headshot_url": _image_href(athlete.get("headshot")),
                })
    return rows


def _roster_player_rows(summary: dict) -> list[dict]:
    rows: list[dict] = []
    for roster_block in summary.get("rosters", []) or []:
        team = (roster_block.get("team") or {}).get("displayName")
        for entry in roster_block.get("roster", []) or []:
            athlete = entry.get("athlete", {}) or {}
            game_lines: list[str] = []
            pos = (entry.get("position") or {}).get("abbreviation") or ""
            is_gk = pos == "G"
            priority = (
                "totalGoals", "goalAssists", "totalShots", "shotsOnTarget",
                "yellowCards", "redCards", "foulsCommitted", "saves", "goalsConceded",
            )
            stat_by_name = {s.get("name"): s for s in (entry.get("stats") or [])}
            seen: set[str] = set()
            for key in priority:
                stat = stat_by_name.get(key)
                if not stat:
                    continue
                if key == "goalsConceded" and not is_gk:
                    continue
                val = stat.get("displayValue")
                if val is None or val in ("0", "0.0", "-", ""):
                    continue
                label = stat.get("displayName") or stat.get("abbreviation")
                if label:
                    game_lines.append(f"{label}: {val}")
                    seen.add(key)
            for stat in entry.get("stats") or []:
                key = stat.get("name")
                if key in seen or key == "appearances":
                    continue
                if key == "goalsConceded" and not is_gk:
                    continue
                val = stat.get("displayValue")
                if val is None or val in ("0", "0.0", "-", ""):
                    continue
                label = stat.get("displayName") or stat.get("abbreviation")
                if label:
                    game_lines.append(f"{label}: {val}")
            rows.append({
                "athlete_id": athlete.get("id"),
                "name": athlete.get("displayName"),
                "short_name": athlete.get("shortName") or "",
                "team": team,
                "position": (entry.get("position") or {}).get("abbreviation"),
                "game_stats": {"lines": game_lines},
                "starter": entry.get("starter"),
                "jersey_images": athlete.get("jerseyImages") or [],
            })
    return rows


def _teams_from_summary(summary: dict) -> list[tuple[str, str]]:
    teams: list[tuple[str, str]] = []
    seen: set[str] = set()
    for competition in summary.get("header", {}).get("competitions") or []:
        for competitor in competition.get("competitors") or []:
            team = competitor.get("team") or {}
            team_id = team.get("id")
            if not team_id:
                continue
            tid = str(team_id)
            if tid in seen:
                continue
            seen.add(tid)
            teams.append((tid, team.get("displayName") or team.get("name") or "Team"))
    return teams


async def _fetch_team_roster_rows(league: str, team_id: str, team_name: str) -> list[dict]:
    path = espn_path(league)
    url = f"{ESPN_SITE}/{path}/teams/{team_id}/roster"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(url)
            r.raise_for_status()
            data = r.json()
    except Exception:
        return []

    rows: list[dict] = []
    for athlete in data.get("athletes") or []:
        rows.append({
            "athlete_id": athlete.get("id"),
            "name": athlete.get("displayName") or athlete.get("fullName"),
            "short_name": athlete.get("shortName") or "",
            "team": team_name,
            "position": (athlete.get("position") or {}).get("abbreviation"),
            "game_stats": {"lines": ["Pre-match squad (game has not started)."]},
            "starter": None,
            "jersey_images": athlete.get("jerseyImages") or [],
            "headshot_url": _image_href(athlete.get("headshot")),
            "from_squad": True,
        })
    return rows


async def find_player_in_team_rosters(
    summary: dict, player_name: str, league: str
) -> dict | None:
    q = player_name.lower().strip()
    if not q:
        return None

    best = None
    best_score = 0
    for team_id, team_name in _teams_from_summary(summary):
        for row in await _fetch_team_roster_rows(league, team_id, team_name):
            name = (row.get("name") or "").lower()
            short = (row.get("short_name") or "").lower()
            score = _match_score(name, short, q)
            if score > best_score:
                best_score = score
                best = row

    if best_score > 0:
        return best
    return None


def find_player_in_summary(summary: dict, player_name: str, league: str) -> dict | None:
    q = player_name.lower().strip()
    if not q:
        return None

    rows = _boxscore_player_rows(summary)
    if not rows:
        rows = _roster_player_rows(summary)

    best = None
    best_score = 0
    for row in rows:
        name = (row.get("name") or "").lower()
        short = (row.get("short_name") or "").lower()
        score = _match_score(name, short, q)
        if score > best_score:
            best_score = score
            best = row

    if best_score > 0:
        return best
    return None


def resolve_thumbnail_url(
    player: dict,
    profile: dict | None,
    league: str,
) -> str | None:
    """Best available player image: headshot, jersey render, country flag, or team logo."""
    if player.get("headshot_url"):
        return player["headshot_url"]

    if profile:
        headshot = _image_href(profile.get("headshot"))
        if headshot:
            return headshot

    athlete_id = player.get("athlete_id")
    slug = _HEADSHOT_SLUG.get(league.lower())
    if athlete_id and slug:
        return f"https://a.espncdn.com/i/headshots/{slug}/players/full/{athlete_id}.png"

    for img in player.get("jersey_images") or []:
        rel = img.get("rel") or []
        if "default" in rel and img.get("href"):
            return img["href"]

    if profile:
        flag = _image_href(profile.get("flag"))
        if flag:
            return flag
        team = profile.get("team") or {}
        logo = _pick_logo_url(team.get("logos"))
        if logo:
            return logo

    return None


def _format_game_stats(player: dict, league: str) -> list[str]:
    stats = player.get("game_stats") or {}
    if stats.get("lines"):
        return list(stats["lines"])

    lines: list[str] = []
    label_map = {
        "minutes": "Minutes",
        "points": "Points",
        "rebounds": "Rebounds",
        "assists": "Assists",
        "steals": "Steals",
        "blocks": "Blocks",
        "turnovers": "Turnovers",
        "fieldGoalsMade-fieldGoalsAttempted": "FG",
        "threePointFieldGoalsMade-threePointFieldGoalsAttempted": "3PT",
        "freeThrowsMade-freeThrowsAttempted": "FT",
        "plusMinus": "+/-",
    }
    for key, label in label_map.items():
        val = stats.get(key)
        if val not in (None, "", "-"):
            lines.append(f"{label}: {val}")

    for key, val in stats.items():
        if key in label_map or val in (None, "", "-"):
            continue
        lines.append(f"{key}: {val}")

    return lines


async def fetch_athlete_profile(athlete_id: str, league: str) -> dict | None:
    sport = _ATHLETE_SPORT.get(league.lower())
    if not sport or not athlete_id:
        return None
    url = f"{ESPN_COMMON}/{sport}/athletes/{athlete_id}"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(url)
            r.raise_for_status()
            data = r.json()
    except Exception:
        return None
    return data.get("athlete") or data


def _profile_facts(athlete: dict) -> list[str]:
    lines: list[str] = []
    team = (athlete.get("team") or {}).get("displayName")
    if team:
        lines.append(f"Team: {team}")
    pos = (athlete.get("position") or {}).get("abbreviation")
    if pos:
        lines.append(f"Position: {pos}")
    for key, label in (
        ("displayHeight", "Height"),
        ("displayWeight", "Weight"),
        ("displayExperience", "Experience"),
        ("displayBirthPlace", "Born"),
        ("displayDOB", "DOB"),
        ("age", "Age"),
        ("debutYear", "Debut"),
    ):
        val = athlete.get(key)
        if val not in (None, ""):
            lines.append(f"{label}: {val}")
    college = athlete.get("college") or {}
    if isinstance(college, dict) and college.get("name"):
        lines.append(f"College: {college['name']}")
    return lines


def _profile_season_stats(athlete: dict) -> list[str]:
    summary = athlete.get("statsSummary") or {}
    title = summary.get("displayName")
    lines: list[str] = []
    if title:
        lines.append(title)
    for stat in summary.get("statistics") or []:
        val = stat.get("displayValue")
        if val in (None, "", "0", "0.0"):
            continue
        label = stat.get("displayName") or stat.get("abbreviation")
        if label:
            lines.append(f"  {label}: {val}")
    return lines


def format_player_stats_text(
    player: dict,
    league: str,
    profile: dict | None = None,
) -> str:
    name = player.get("name") or "Player"
    lines = [name]

    meta: list[str] = []
    if player.get("team"):
        meta.append(str(player["team"]))
    if player.get("position"):
        meta.append(str(player["position"]))
    if meta:
        lines.append(" · ".join(meta))

    game_lines = _format_game_stats(player, league)
    if game_lines:
        lines.append("")
        lines.append("This match:")
        lines.extend(f"  {line}" for line in game_lines)
    elif player.get("starter") is False:
        lines.append("")
        lines.append("This match: on the roster (limited box score data).")

    if profile:
        facts = _profile_facts(profile)
        season = _profile_season_stats(profile)
        if facts:
            lines.append("")
            lines.append("Player profile:")
            lines.extend(f"  {line}" for line in facts)
        if season:
            lines.append("")
            lines.append("Season / career:")
            lines.extend(season)

    if not game_lines and not profile:
        lines.append("")
        lines.append("No detailed stats available for this player in the current feed.")

    return "\n".join(lines)


async def build_player_stats(
    summary: dict,
    player_name: str,
    league: str,
) -> dict:
    q = player_name.strip()
    if not q:
        return {"available": False, "text": "Enter a player name to search."}

    player = find_player_in_summary(summary, q, league)
    if not player and league.lower() == "fifa":
        player = await find_player_in_team_rosters(summary, q, league)
    if not player:
        return {
            "available": False,
            "text": (
                f"Player '{player_name}' not found for this match. "
                "Try a last name, or pick a game where that player is on one of the teams."
            ),
        }

    profile = None
    athlete_id = player.get("athlete_id")
    if athlete_id:
        profile = await fetch_athlete_profile(str(athlete_id), league)

    text = format_player_stats_text(player, league, profile)
    headshot_url = resolve_thumbnail_url(player, profile, league)
    return {
        "available": True,
        "player": player.get("name"),
        "athlete_id": athlete_id,
        "headshot_url": headshot_url,
        "game_stats": player.get("game_stats"),
        "text": text,
    }
