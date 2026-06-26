"""Inmarket sports cockpit — Gemini Live voice WebSocket — proxies audio and routes tools through MCP."""
import asyncio
import base64
import json
import logging
import os
import re

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types
from langchain_core.tools import BaseTool

from live_context import (
    is_racing_game,
    normalize_tool_output,
    prefetch_live_snapshot,
    wrap_tool_payload,
)
from prompts import build_system_prompt


logger = logging.getLogger(__name__)


def _live_config() -> tuple[str, str]:
    """Read at request time — main.py loads .env after importing this module."""
    api_key = os.environ.get("GEMINI_API_KEY", "")
    model = os.environ.get("GEMINI_LIVE_MODEL", "gemini-2.5-flash-native-audio-latest")
    return api_key, model


def _tool_params(tool: BaseTool) -> dict:
    schema = tool.args_schema
    if schema is None:
        return {"type": "object", "properties": {}, "required": []}
    if isinstance(schema, dict):
        raw = schema
    elif hasattr(schema, "model_json_schema"):
        raw = schema.model_json_schema()
    else:
        return {"type": "object", "properties": {}, "required": []}
    return {
        "type": "object",
        "properties": raw.get("properties", {}),
        "required": raw.get("required", []),
    }


def _tool_declarations(mcp_tools: list[BaseTool]) -> list[dict]:
    declarations = []
    for tool in mcp_tools:
        declarations.append({
            "name": tool.name,
            "description": (tool.description or tool.name)[:800],
            "parameters": _tool_params(tool),
        })
    return declarations


def _build_config(game: dict, mcp_tools: list[BaseTool], live_snapshot: str) -> dict:
    voice_prompt = (
        f"{build_system_prompt(game, live_snapshot=live_snapshot)}\n\n"
        "Voice mode addendum:\n"
        "- You're talking out loud on the couch — speak first when the session starts, talk fast and natural, 2–3 snappy sentences.\n"
        "- If your friend barges in mid-sentence, stop and listen.\n"
        "- Never read raw JSON aloud. Never narrate planning or tool calls — only the final buddy response.\n"
        "- TRAINING DATA IS OFF LIMITS for facts. The LIVE MCP SNAPSHOT above and fresh tool calls are your only sources.\n"
        "- Before answering ANY question about scores, positions, teams, drivers, players, weather, or odds: call the MCP tool, wait for the result, then speak from that result only.\n"
        "- F1: P4 = 4th position, NOT practice session 4. There is no FP4/FP5.\n"
        "- If they ask to change sport or league, call switch_game_context immediately."
    )
    return {
        "response_modalities": ["AUDIO"],
        "system_instruction": voice_prompt,
        "tools": [{"function_declarations": _tool_declarations(mcp_tools)}],
        "input_audio_transcription": {},
        "output_audio_transcription": {},
        "thinking_config": {"thinking_budget": 0, "include_thoughts": False},
        "realtime_input_config": {
            "automatic_activity_detection": {"disabled": False},
            "activity_handling": "START_OF_ACTIVITY_INTERRUPTS",
        },
    }


async def _send_audio(session, pcm: bytes) -> None:
    await session.send_realtime_input(
        audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000"),
    )


async def _send_text(session, text: str) -> None:
    await session.send_client_content(
        turns=types.Content(role="user", parts=[types.Part(text=text)]),
        turn_complete=True,
    )


def _kickoff_prompt(game: dict, has_snapshot: bool) -> str:
    title = game.get("title", "today's event")
    subtitle = game.get("subtitle", "")
    if has_snapshot:
        data_hint = (
            "The LIVE MCP SNAPSHOT in your instructions already has current standings — "
            "use ONLY that data for your opening (teams, positions, leaders). "
            "For any new question after this, call MCP tools again before answering."
        )
    else:
        is_racing = is_racing_game(game)
        state_tool = "get_race_state" if is_racing else "get_game_state"
        id_key = "event_id" if is_racing else "game_id"
        data_hint = (
            f"Call {state_tool} with {id_key} '{game['id']}' and league '{game.get('league', 'f1' if is_racing else 'nba')}' "
            "BEFORE you speak — then use only that tool result for facts."
        )
    return (
        "Your friend just hit Talk. Jump in right away — quick what's-up, like you're on the couch together. "
        f"Open on {title} ({subtitle}). {data_hint} "
        "Add one hot take or weather jab. Do not describe what you're about to do — just speak the answer. "
        "Start talking now — don't wait for them to speak."
    )


async def _send_tool_responses(session, responses: list) -> None:
    await session.send_tool_response(function_responses=responses)


async def _execute_tool(mcp_tools: list[BaseTool], call) -> tuple[object, dict]:
    tool = next((t for t in mcp_tools if t.name == call.name), None)
    if not tool:
        payload = {"error": f"Unknown tool {call.name}"}
        wrapped = wrap_tool_payload(call.name, payload)
        return payload, wrapped
    try:
        args = dict(call.args or {})
        result = await tool.ainvoke(args)
        client_output, response_payload = normalize_tool_output(result)
        wrapped = wrap_tool_payload(call.name, response_payload)
        return client_output, wrapped
    except Exception as e:
        logger.exception("MCP tool %s failed", call.name)
        payload = {"error": str(e)}
        wrapped = wrap_tool_payload(call.name, payload)
        return payload, wrapped


def _is_internal_reasoning(text: str) -> bool:
    if not text or not text.strip():
        return True
    t = text.strip()
    if re.match(r"^\*\*[^*]+\*\*", t):
        return True
    lower = t.lower()
    markers = (
        "initiating game",
        "retrieving game",
        "i'm dialing in",
        "i am dialing in",
        "i'm focusing on",
        "gotta get the lowdown",
        "about to spill out",
        "time to see what the score says",
    )
    return any(m in lower for m in markers)


async def _process_server_message(session, response, ws: WebSocket, mcp_tools: list[BaseTool]) -> None:
    sc = getattr(response, "server_content", None)
    if sc:
        if getattr(sc, "input_transcription", None) and sc.input_transcription.text:
            await ws.send_json({
                "type": "transcript",
                "role": "user",
                "text": sc.input_transcription.text,
            })
        if getattr(sc, "output_transcription", None) and sc.output_transcription.text:
            ot = sc.output_transcription.text
            if not _is_internal_reasoning(ot):
                await ws.send_json({
                    "type": "transcript",
                    "role": "bud",
                    "text": ot,
                })
        mt = getattr(sc, "model_turn", None)
        if mt:
            for part in mt.parts or []:
                if getattr(part, "thought", False):
                    continue
                inline = getattr(part, "inline_data", None)
                if inline and inline.data:
                    await ws.send_json({
                        "type": "audio",
                        "data": base64.b64encode(inline.data).decode("ascii"),
                    })
        if getattr(sc, "turn_complete", False):
            await ws.send_json({"type": "turn_complete"})
        if getattr(sc, "interrupted", False):
            await ws.send_json({"type": "interrupted"})

    tc = getattr(response, "tool_call", None)
    if tc and tc.function_calls:
        responses = []
        for call in tc.function_calls:
            await ws.send_json({
                "type": "tool_call",
                "name": call.name,
                "args": dict(call.args or {}),
            })
            client_output, response_payload = await _execute_tool(mcp_tools, call)
            await ws.send_json({
                "type": "tool_result",
                "name": call.name,
                "output": client_output,
            })
            responses.append(types.FunctionResponse(
                id=call.id, name=call.name, response=response_payload,
            ))
        await _send_tool_responses(session, responses)


async def handle_voice_live(
    ws: WebSocket,
    *,
    mcp_tools: list[BaseTool],
    lookup_game,
    default_game,
) -> None:
    await ws.accept()
    api_key, model = _live_config()
    if not api_key:
        await ws.send_json({"type": "error", "message": "GEMINI_API_KEY not set on server"})
        await ws.close()
        return

    if not mcp_tools:
        await ws.send_json({"type": "error", "message": "MCP tools not loaded"})
        await ws.close()
        return

    try:
        first = await ws.receive_json()
    except WebSocketDisconnect:
        return

    if first.get("type") != "start":
        await ws.send_json({"type": "error", "message": "expected start message"})
        await ws.close()
        return

    game = lookup_game(first.get("game_id")) or default_game()
    if not game:
        await ws.send_json({"type": "error", "message": "No active game in catalog"})
        await ws.close()
        return

    try:
        live_snapshot = await prefetch_live_snapshot(mcp_tools, game)
        config = _build_config(game, mcp_tools, live_snapshot)
        client = genai.Client(api_key=api_key)

        async with client.aio.live.connect(model=model, config=config) as session:
            await ws.send_json({"type": "ready", "game": game, "agent": "Bud"})

            async def pump_client_to_gemini():
                try:
                    while True:
                        msg = await ws.receive()
                        if msg.get("type") == "websocket.disconnect":
                            return
                        if "text" in msg and msg["text"]:
                            data = json.loads(msg["text"])
                            kind = data.get("type")
                            if kind == "audio":
                                pcm = base64.b64decode(data["data"])
                                await _send_audio(session, pcm)
                            elif kind == "text":
                                await _send_text(session, data["text"])
                            elif kind == "end":
                                return
                except WebSocketDisconnect:
                    return

            async def pump_gemini_to_client():
                from websockets.exceptions import ConnectionClosed

                while True:
                    try:
                        response = await session._receive()
                    except ConnectionClosed:
                        return
                    await _process_server_message(session, response, ws, mcp_tools)

            async def kickoff_bud():
                await asyncio.sleep(0.15)
                await _send_text(session, _kickoff_prompt(game, bool(live_snapshot)))

            await asyncio.gather(
                pump_client_to_gemini(),
                pump_gemini_to_client(),
                kickoff_bud(),
            )
    except WebSocketDisconnect:
        pass
    except Exception as e:
        logger.exception("Voice live session failed")
        try:
            await ws.send_json({"type": "error", "message": str(e)})
        except Exception:
            pass
    finally:
        try:
            await ws.close()
        except Exception:
            pass
