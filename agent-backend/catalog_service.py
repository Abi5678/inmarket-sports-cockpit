"""Inmarket sports cockpit — Catalog API helpers — proxies MCP-aligned game directory for FastAPI."""
import sys
from pathlib import Path

_MCP_DIR = Path(__file__).resolve().parent.parent / "mcp-server"
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))

from catalog import build_directory

__all__ = ["build_directory", "get_game_directory"]


async def get_game_directory(mcp_connected: bool) -> dict:
    directory = await build_directory(enrich_live=True)
    directory["mcp_connected"] = mcp_connected
    if not mcp_connected:
        directory["status"] = "initializing"
    elif not directory.get("games"):
        directory["status"] = "empty"
    return directory
