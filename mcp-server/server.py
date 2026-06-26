"""Inmarket sports cockpit — MCP server (ESPN tools for live sports data)."""
import json

import httpx
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field

from catalog import build_directory, espn_path, league_model
from engagement import build_engagement_hub
from players import build_player_stats
from racing import (
    fetch_racing_commentary,
    fetch_racing_scoreboard,
    find_competition_by_session,
    find_driver_in_event,
    find_event,
    format_driver_result_text,
    format_race_state_text,
    format_session_results_text,
    get_race_state_data,
)

# Initialize FastMCP server
mcp = FastMCP("Inmarket sports cockpit Server")

# --- ESPN API Helpers ---
ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports"


async def fetch_espn_summary(game_id: str, league: str = "nba") -> dict:
    path = espn_path(league)
    url = f"{ESPN_BASE}/{path}/summary"
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(url, params={"event": game_id})
        r.raise_for_status()
        return r.json()


# --- Pydantic Schemas for Tools ---

class GameStateArgs(BaseModel):
    game_id: str = Field(..., description="The ESPN game ID (e.g., '401585601')")
    league: str = Field("nba", description="The sports league (e.g., 'nba', 'nfl', 'f1')")

class PlayerStatsArgs(BaseModel):
    game_id: str = Field(..., description="The ESPN game ID")
    player_name: str = Field(..., description="The name of the player to search for")
    league: str = Field("nba", description="The sports league")

class WeatherArgs(BaseModel):
    latitude: float = Field(..., description="Latitude of the stadium or circuit")
    longitude: float = Field(..., description="Longitude of the stadium or circuit")

class OddsArgs(BaseModel):
    game_id: str = Field(..., description="The ESPN game ID")
    league: str = Field("nba", description="The sports league")

class RaceStateArgs(BaseModel):
    event_id: str = Field(..., description="The ESPN race weekend event ID (e.g., '600057436')")
    league: str = Field("f1", description="The racing league (e.g., 'f1')")

class SessionResultsArgs(BaseModel):
    event_id: str = Field(..., description="The ESPN race weekend event ID")
    session: str | None = Field(
        None,
        description=(
            "Session name: FP1, FP2, FP3, Qual, Sprint, or Race. "
            "Omit for the active/latest session. "
            "Do NOT pass P4/P5 — those are grid positions, not sessions. F1 has no FP4 or FP5."
        ),
    )
    league: str = Field("f1", description="The racing league")

class DriverResultArgs(BaseModel):
    event_id: str = Field(..., description="The ESPN race weekend event ID")
    driver_name: str = Field(..., description="Driver name to look up (e.g., 'Max Verstappen')")
    session: str | None = Field(
        None,
        description=(
            "Optional session: FP1, FP2, FP3, Qual, Sprint, or Race. "
            "Omit when the fan means grid/finish position (P1–P20). "
            "Never pass P4 as a session — that means 4th place."
        ),
    )
    league: str = Field("f1", description="The racing league")

class EngagementHubArgs(BaseModel):
    game_id: str = Field(..., description="The ESPN game or race event ID to bind the watch room to")
    platform: str = Field("Discord", description="Community platform (e.g., Discord, Slack, Teams)")


class SwitchGameArgs(BaseModel):
    league: str = Field(
        ...,
        description="Target league id or alias (nba, nfl, mlb, fifa, f1, or phrases like 'formula 1')",
    )
    game_id: str | None = Field(None, description="Optional specific ESPN event/game id")
    title_query: str | None = Field(
        None,
        description="Optional fuzzy match on event title (e.g. 'Austrian GP', 'Knicks')",
    )


LEAGUE_ALIASES = {
    "f1": "f1",
    "formula 1": "f1",
    "formula one": "f1",
    "formula1": "f1",
    "formulae 1": "f1",
    "nba": "nba",
    "basketball": "nba",
    "nfl": "nfl",
    "football": "nfl",
    "mlb": "mlb",
    "baseball": "mlb",
    "fifa": "fifa",
    "soccer": "fifa",
    "world cup": "fifa",
    "fifa world cup": "fifa",
    "epl": "fifa",
    "premier league": "fifa",
}


def _normalize_league(raw: str) -> str:
    return LEAGUE_ALIASES.get((raw or "").strip().lower(), (raw or "").strip().lower())


def _pick_catalog_game(league_games: list[dict], *, game_id: str | None, title_query: str | None) -> dict | None:
    if game_id:
        for game in league_games:
            if str(game.get("id")) == str(game_id):
                return game
    if title_query:
        query = title_query.lower()
        for game in league_games:
            haystack = " ".join(
                str(game.get(key, "")) for key in ("title", "subtitle", "venue")
            ).lower()
            if query in haystack:
                return game
    active = [
        game for game in league_games
        if (game.get("status") or "").lower() not in ("final", "completed")
    ]
    pool = active or league_games
    return pool[0] if pool else None


# --- MCP Tools ---

@mcp.tool()
async def list_game_catalog() -> str:
    """List the active production game catalog grouped by league (id, title, venue, coordinates)."""
    try:
        directory = await build_directory(enrich_live=True)
        return json.dumps(directory, default=str)
    except Exception as e:
        return json.dumps({"status": "error", "message": str(e)})


@mcp.tool()
async def switch_game_context(
    league: str,
    game_id: str | None = None,
    title_query: str | None = None,
) -> str:
    """Switch the cockpit UI to a different sport league or specific event. Use when the user asks to change sport, league, or match (e.g. 'switch to F1', 'show NBA', 'open the Austrian GP')."""
    try:
        target_league = _normalize_league(league)
        directory = await build_directory(enrich_live=True)
        league_games = (directory.get("by_league") or {}).get(target_league, [])
        if not league_games:
            return json.dumps({
                "action": "switch_game",
                "status": "error",
                "message": f"No active events found for league '{target_league}'.",
                "league": target_league,
            })

        chosen = _pick_catalog_game(league_games, game_id=game_id, title_query=title_query)
        if not chosen:
            return json.dumps({
                "action": "switch_game",
                "status": "error",
                "message": "Requested event not found in catalog.",
                "league": target_league,
            })

        return json.dumps({
            "action": "switch_game",
            "status": "ok",
            "league": target_league,
            "game": chosen,
        }, default=str)
    except Exception as e:
        return json.dumps({"action": "switch_game", "status": "error", "message": str(e)})


@mcp.tool()
async def get_race_state(event_id: str, league: str = "f1") -> str:
    """Fetch the current F1 race weekend session status, leader, and top 3 positions."""
    try:
        state = await get_race_state_data(event_id, league=league)
        return format_race_state_text(state)
    except Exception as e:
        return f"Error fetching race state: {str(e)}"


@mcp.tool()
async def get_session_results(event_id: str, session: str | None = None, league: str = "f1") -> str:
    """Fetch the full running order for an F1 session (active session if session is omitted)."""
    try:
        scoreboard = await fetch_racing_scoreboard(league)
        event = find_event(scoreboard, event_id)
        if not event:
            return f"Race event '{event_id}' not found."
        competition, note = find_competition_by_session(event, session)
        if not competition:
            return "No session data available for this race weekend."
        text = format_session_results_text(event, competition)
        return f"{note}\n{text}" if note else text
    except Exception as e:
        return f"Error fetching session results: {str(e)}"


@mcp.tool()
async def get_driver_result(
    event_id: str,
    driver_name: str,
    session: str | None = None,
    league: str = "f1",
) -> str:
    """Look up a specific F1 driver's position and team in the current or named session."""
    try:
        scoreboard = await fetch_racing_scoreboard(league)
        event = find_event(scoreboard, event_id)
        if not event:
            return f"Race event '{event_id}' not found."
        competition, note = find_competition_by_session(event, session)
        if not competition:
            return "No session data available for this race weekend."
        driver, competition, lookup_note = find_driver_in_event(event, driver_name, session=session)
        if lookup_note and not note:
            note = lookup_note
        if not driver:
            return f"Driver '{driver_name}' not found in this session."
        return format_driver_result_text(event, competition, driver, preamble=note)
    except Exception as e:
        return f"Error fetching driver result: {str(e)}"


@mcp.tool()
async def get_game_state(game_id: str, league: str = "nba") -> str:
    """Fetch the current live state, score, and clock of a sports game or race session."""
    try:
        if league_model(league) == "racing":
            return await get_race_state(game_id, league=league)

        summary = await fetch_espn_summary(game_id, league)
        comp = summary.get("header", {}).get("competitions", [{}])[0]
        status = comp.get("status", {}).get("type", {}).get("description", "Unknown")
        clock = comp.get("status", {}).get("displayClock", "0:00")
        period = comp.get("status", {}).get("period", 0)

        teams = []
        for c in comp.get("competitors", []):
            teams.append(f"{c.get('team', {}).get('displayName')} ({c.get('score', '0')})")

        return f"Game Status: {status} (Period {period}, Clock: {clock}). Score: {' vs '.join(teams)}"
    except Exception as e:
        return f"Error fetching game state: {str(e)}"


@mcp.tool()
async def get_player_stats(game_id: str, player_name: str, league: str = "nba") -> str:
    """Fetch box score stats and ESPN player profile (season/career facts) for a player in a game."""
    try:
        if league_model(league) == "racing":
            return (
                f"F1 uses driver results, not box scores. "
                f"Use get_driver_result(event_id='{game_id}', driver_name='{player_name}', league='{league}')."
            )

        summary = await fetch_espn_summary(game_id, league)
        result = await build_player_stats(summary, player_name, league)
        return result.get("text") or f"Player '{player_name}' not found in this match."
    except Exception as e:
        return f"Error fetching player stats: {str(e)}"


@mcp.tool()
async def get_recent_plays(game_id: str, league: str = "nba", count: int = 12) -> str:
    """Fetch the most recent plays or live commentary from a game or race session."""
    try:
        if league_model(league) == "racing":
            feed = await fetch_racing_commentary(game_id, league=league, count=count)
            return feed.get("text") or "No session commentary available."

        summary = await fetch_espn_summary(game_id, league)
        plays = summary.get("plays", []) or []
        if plays:
            lines = []
            for p in plays[-count:]:
                period = p.get("period", {}).get("number", "?")
                clock = p.get("clock", {}).get("displayValue", "")
                text = p.get("text", "")
                score = f"{p.get('awayScore', '')}-{p.get('homeScore', '')}"
                lines.append(f"Q{period} {clock} ({score}): {text}")
            return "\n".join(lines)

        commentary = summary.get("commentary", []) or []
        if commentary:
            lines = []
            for item in commentary[-count:]:
                minute = (item.get("time") or {}).get("displayValue", "")
                text = item.get("text", "")
                lines.append(f"{minute}: {text}" if minute else text)
            return "\n".join(lines)

        key_events = summary.get("keyEvents", []) or []
        if key_events:
            lines = []
            for event in key_events[-count:]:
                clock = (event.get("clock") or {}).get("displayValue", "")
                label = (event.get("type") or {}).get("text", "Event")
                lines.append(f"{clock}: {label}" if clock else label)
            return "\n".join(lines)

        return "No live commentary available for this fixture yet."
    except Exception as e:
        return f"Error fetching recent plays: {str(e)}"


@mcp.tool()
async def get_stadium_weather(latitude: float, longitude: float) -> str:
    """Fetch the current live weather conditions for a stadium or circuit using Open-Meteo."""
    try:
        url = f"https://api.open-meteo.com/v1/forecast?latitude={latitude}&longitude={longitude}&current=temperature_2m,precipitation,wind_speed_10m&temperature_unit=fahrenheit&wind_speed_unit=mph"
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(url)
            r.raise_for_status()
            data = r.json()
            current = data.get("current", {})
            temp = current.get("temperature_2m")
            wind = current.get("wind_speed_10m")
            precip = current.get("precipitation")
            return f"Current Weather: {temp}°F, Wind: {wind} mph, Precipitation: {precip} inches."
    except Exception as e:
        return f"Error fetching weather: {str(e)}"


@mcp.tool()
async def get_betting_odds(game_id: str, league: str = "nba") -> str:
    """Fetch the live betting lines, spread, and over/under for a game."""
    try:
        if league_model(league) == "racing":
            return "Betting odds are not available for F1 sessions via this feed."

        summary = await fetch_espn_summary(game_id, league)
        pickcenter = summary.get("pickcenter", [])
        if not pickcenter:
            return "No betting odds available for this game."

        odds = pickcenter[0]
        provider = odds.get("provider", {}).get("name", "Consensus")
        spread = odds.get("details", "N/A")
        over_under = odds.get("overUnder", "N/A")

        return f"Odds (via {provider}): Spread: {spread}, Over/Under: {over_under}"
    except Exception as e:
        return f"Error fetching betting odds: {str(e)}"


@mcp.tool()
async def create_engagement_hub(game_id: str, platform: str = "Discord") -> str:
    """Create a synchronized enterprise watch party room for producers and fan communities."""
    try:
        hub = build_engagement_hub(game_id, platform)
        return hub["text"]
    except Exception as e:
        return f"Error creating engagement hub: {str(e)}"


if __name__ == "__main__":
    mcp.run(transport='stdio')
