"""Inmarket sports cockpit — Tool implementations exposed to Gemini Live. Each returns plain JSON-serializable dicts."""
from . import espn, games


def _league_for(game_id: str) -> str:
    game = games.get(game_id)
    return (game or {}).get("league", "nba")


async def get_game_state(game_id: str) -> dict:
    summary = await espn.fetch_summary(game_id, league=_league_for(game_id))
    state = espn.game_state(summary)
    lds = espn.leaders(summary)
    return {"state": state, "leaders": lds[:8]}


async def get_recent_plays(game_id: str, count: int = 12) -> dict:
    summary = await espn.fetch_summary(game_id, league=_league_for(game_id))
    return {"plays": espn.recent_plays(summary, count=count)}


async def get_player_line(game_id: str, player: str) -> dict:
    summary = await espn.fetch_summary(game_id, league=_league_for(game_id))
    line = espn.player_line(summary, player)
    if not line:
        return {"error": f"No player matched '{player}' in this game"}
    return line


async def get_top_performers(game_id: str, stat: str = "points", n: int = 3) -> dict:
    summary = await espn.fetch_summary(game_id, league=_league_for(game_id))
    return {"stat": stat, "top": espn.top_performers(summary, stat=stat, n=n)}


TOOL_DECLARATIONS = [
    {
        "name": "get_game_state",
        "description": "Score, period, clock, both team line scores, and top statistical leaders for the current game. Call this first when the user asks anything score- or status-related.",
        "parameters": {
            "type": "object",
            "properties": {"game_id": {"type": "string"}},
            "required": ["game_id"],
        },
    },
    {
        "name": "get_recent_plays",
        "description": "Most recent N plays in chronological order, with period, clock, and running score. Use for 'what just happened', 'last X minutes', 'how did they score'.",
        "parameters": {
            "type": "object",
            "properties": {
                "game_id": {"type": "string"},
                "count": {"type": "integer", "description": "How many recent plays, default 12"},
            },
            "required": ["game_id"],
        },
    },
    {
        "name": "get_player_line",
        "description": "Full stat line for one player (minutes, points, rebounds, assists, FG, 3PT, etc.). Use whenever the user names a player.",
        "parameters": {
            "type": "object",
            "properties": {
                "game_id": {"type": "string"},
                "player": {"type": "string", "description": "Player name, last name is fine"},
            },
            "required": ["game_id", "player"],
        },
    },
    {
        "name": "get_top_performers",
        "description": "Top N players in this game by a stat. Use for 'who scored the most', 'top rebounder', 'who led in assists', etc.",
        "parameters": {
            "type": "object",
            "properties": {
                "game_id": {"type": "string"},
                "stat": {
                    "type": "string",
                    "description": "One of: points, rebounds, assists, steals, blocks, threes, plusminus",
                },
                "n": {"type": "integer", "description": "How many players, default 3"},
            },
            "required": ["game_id"],
        },
    },
]

DISPATCH = {
    "get_game_state": get_game_state,
    "get_recent_plays": get_recent_plays,
    "get_player_line": get_player_line,
    "get_top_performers": get_top_performers,
}
