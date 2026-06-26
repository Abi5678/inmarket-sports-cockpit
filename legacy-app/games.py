"""Inmarket sports cockpit — Curated game catalog. Each entry is a recent finished playoff game with rich data."""

GAMES = [
    {
        "id": "401873344",
        "league": "nba",
        "title": "Knicks @ Cavaliers",
        "subtitle": "NBA Eastern Conference Finals — 2026-05-25",
        "final": "NY 130, CLE 93",
    },
    {
        "id": "401873200",
        "league": "nba",
        "title": "Thunder @ Spurs",
        "subtitle": "NBA Western Conference Finals — 2026-05-24",
        "final": "OKC 82, SA 103",
    },
]

DEFAULT_GAME_ID = "401873344"


def get(game_id: str) -> dict | None:
    return next((g for g in GAMES if g["id"] == game_id), None)
