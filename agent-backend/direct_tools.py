"""In-process ESPN tool wrappers for serverless hosts where MCP stdio cannot run."""
from __future__ import annotations

import sys
from pathlib import Path

from langchain_core.tools import BaseTool, StructuredTool

_MCP_DIR = Path(__file__).resolve().parent.parent / "mcp-server"
if str(_MCP_DIR) not in sys.path:
    sys.path.insert(0, str(_MCP_DIR))

import server as mcp_tools  # noqa: E402

_DIRECT_TOOL_NAMES = (
    "list_game_catalog",
    "switch_game_context",
    "get_race_state",
    "get_session_results",
    "get_driver_result",
    "get_game_state",
    "get_player_stats",
    "get_recent_plays",
    "get_stadium_weather",
    "get_betting_odds",
    "create_engagement_hub",
)


def build_direct_tools() -> list[BaseTool]:
    tools: list[BaseTool] = []
    for name in _DIRECT_TOOL_NAMES:
        fn = getattr(mcp_tools, name, None)
        if not callable(fn):
            continue
        tools.append(
            StructuredTool.from_function(
                coroutine=fn,
                name=name,
                description=(fn.__doc__ or name).strip(),
            )
        )
    return tools
