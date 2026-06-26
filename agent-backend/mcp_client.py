"""Inmarket sports cockpit — MCP stdio client — persistent session for the app lifetime."""
import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

REPO_ROOT = Path(__file__).resolve().parent.parent
MCP_SERVER_PATH = REPO_ROOT / "mcp-server" / "server.py"
MCP_SERVER_NAME = "inmarket_sports_cockpit"


def _mcp_command() -> str:
    cmd = os.getenv("MCP_SERVER_COMMAND", "").strip()
    return cmd or sys.executable


def build_mcp_client() -> MultiServerMCPClient:
    return MultiServerMCPClient(
        {
            MCP_SERVER_NAME: {
                "transport": "stdio",
                "command": _mcp_command(),
                "args": [str(MCP_SERVER_PATH)],
            }
        }
    )


class McpSessionManager:
    """Keeps a persistent MCP stdio session alive across agent requests."""

    def __init__(self) -> None:
        self._client = build_mcp_client()
        self._stack = AsyncExitStack()
        self._session = None
        self.tools: list[BaseTool] = []

    async def start(self) -> list[BaseTool]:
        self._session = await self._stack.enter_async_context(
            self._client.session(MCP_SERVER_NAME)
        )
        self.tools = await load_mcp_tools(self._session)
        return self.tools

    async def stop(self) -> None:
        await self._stack.aclose()
        self._session = None
        self.tools = []
