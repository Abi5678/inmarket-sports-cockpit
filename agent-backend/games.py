"""Inmarket sports cockpit — Game catalog re-exports — agent-backend uses shared mcp-server catalog."""
import sys
from pathlib import Path

_MCP_DIR = Path(__file__).resolve().parent.parent / "mcp-server"
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))

from catalog import DEFAULT_GAME_ID, GAMES, LEAGUE_META, build_directory, espn_path, get, league_model

__all__ = [
    "GAMES",
    "DEFAULT_GAME_ID",
    "LEAGUE_META",
    "build_directory",
    "espn_path",
    "get",
    "league_model",
]
