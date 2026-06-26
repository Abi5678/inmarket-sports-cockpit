"""Inmarket sports cockpit — Prefetch live ESPN data via MCP for grounding agent responses."""
import json
import logging

from langchain_core.tools import BaseTool

logger = logging.getLogger(__name__)

MCP_TOOL_INSTRUCTION = (
    "LIVE MCP DATA — this overrides all training memory. "
    "State facts ONLY from the data field below. If missing, say you don't know — do not guess."
)


def is_racing_game(game: dict) -> bool:
    return (game.get("league") or "").lower() == "f1" or game.get("model") == "racing"


def normalize_tool_output(result) -> tuple[object, dict]:
    if isinstance(result, list):
        text = "".join(
            block.get("text", "") if isinstance(block, dict) else str(block)
            for block in result
        )
        client_output = text
        try:
            response_payload = json.loads(text)
        except json.JSONDecodeError:
            response_payload = {"result": text}
        return client_output, response_payload
    if isinstance(result, dict):
        return result, result
    if isinstance(result, str):
        try:
            return result, json.loads(result)
        except json.JSONDecodeError:
            payload = {"result": result}
            return result, payload
    text = str(result)
    return text, {"result": text}


def wrap_tool_payload(tool_name: str, response_payload: dict) -> dict:
    """Mark MCP output as authoritative so the model does not fall back to training data."""
    data = response_payload
    if isinstance(response_payload, dict) and "error" not in response_payload:
        if "result" in response_payload and len(response_payload) == 1:
            data = response_payload["result"]
        elif "data" not in response_payload:
            data = response_payload
    return {
        "source": "MCP_LIVE_FEED",
        "instruction": MCP_TOOL_INSTRUCTION,
        "tool": tool_name,
        "data": data,
    }


async def invoke_mcp_tool(mcp_tools: list[BaseTool], name: str, args: dict) -> str:
    tool = next((t for t in mcp_tools if t.name == name), None)
    if not tool:
        return ""
    try:
        result = await tool.ainvoke(args)
        client_output, _ = normalize_tool_output(result)
        if isinstance(client_output, str):
            return client_output
        return json.dumps(client_output)
    except Exception:
        logger.exception("MCP tool %s failed during prefetch", name)
        return ""


async def prefetch_live_snapshot(mcp_tools: list[BaseTool], game: dict) -> str:
    """Pull authoritative ESPN data via MCP before a session starts."""
    league = (game.get("league") or "nba").lower()
    event_id = game["id"]
    sections: list[str] = []

    if is_racing_game(game):
        state = await invoke_mcp_tool(
            mcp_tools, "get_race_state", {"event_id": event_id, "league": league}
        )
        if state:
            sections.append(f"[get_race_state]\n{state}")
        standings = await invoke_mcp_tool(
            mcp_tools,
            "get_session_results",
            {"event_id": event_id, "league": league},
        )
        if standings:
            sections.append(f"[get_session_results]\n{standings}")
    else:
        state = await invoke_mcp_tool(
            mcp_tools, "get_game_state", {"game_id": event_id, "league": league}
        )
        if state:
            sections.append(f"[get_game_state]\n{state}")

    return "\n\n".join(sections)
