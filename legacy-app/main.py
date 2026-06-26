"""Inmarket sports cockpit — FastAPI app (legacy Gemini Live WebSocket proxy)."""
import asyncio
import base64
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types

from . import espn, games, tools

load_dotenv(override=True)

API_KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL = os.environ.get("GEMINI_LIVE_MODEL", "gemini-2.5-flash-native-audio-latest")

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = FastAPI()


@app.get("/")
async def index():
    return FileResponse(WEB_DIR / "index.html")


app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/api/games")
async def list_games():
    return {"games": games.GAMES, "default": games.DEFAULT_GAME_ID}


@app.get("/api/game-state")
async def game_state_api(game_id: str):
    game = games.get(game_id)
    league = (game or {}).get("league", "nba")
    try:
        summary = await espn.fetch_summary(game_id, league=league)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"state": espn.game_state(summary)}


def _system_instruction(game: dict) -> str:
    return (
        "You are Bud for Inmarket sports cockpit, a friendly, fast-talking sports broadcaster who answers "
        "fan questions about a specific live or recent game. Keep replies tight: "
        "two or three sentences, like a courtside reporter. Always check current data "
        "before answering — call get_game_state first if the user asks anything about "
        "the score, status, or who's winning. Call get_player_line whenever a player is "
        "named. Call get_recent_plays for 'what just happened' style questions. Use the "
        f"game_id '{game['id']}' in every tool call. The game is {game['title']} "
        f"({game['subtitle']}). When reading numbers aloud, say them naturally — "
        "'twenty-eight points' not 'twenty eight'. Never read raw JSON. If a tool "
        "returns an error, say so briefly and offer to try a different angle."
    )


def _build_config(game: dict) -> dict:
    return {
        "response_modalities": ["AUDIO"],
        "system_instruction": _system_instruction(game),
        "tools": [{"function_declarations": tools.TOOL_DECLARATIONS}],
        "input_audio_transcription": {},
        "output_audio_transcription": {},
    }


async def _send_audio(session, pcm: bytes) -> None:
    """Stream a mic PCM chunk to Gemini Live."""
    await session.send_realtime_input(
        audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000"),
    )


async def _send_text(session, text: str) -> None:
    await session.send_client_content(
        turns=types.Content(role="user", parts=[types.Part(text=text)]),
        turn_complete=True,
    )


async def _send_tool_responses(session, responses: list) -> None:
    await session.send_tool_response(function_responses=responses)


async def _process_server_message(session, response, ws: WebSocket) -> None:
    sc = getattr(response, "server_content", None)
    if sc:
        if getattr(sc, "input_transcription", None) and sc.input_transcription.text:
            await ws.send_json({
                "type": "transcript",
                "role": "user",
                "text": sc.input_transcription.text,
            })
        if getattr(sc, "output_transcription", None) and sc.output_transcription.text:
            await ws.send_json({
                "type": "transcript",
                "role": "model",
                "text": sc.output_transcription.text,
            })
        mt = getattr(sc, "model_turn", None)
        if mt:
            for part in mt.parts or []:
                inline = getattr(part, "inline_data", None)
                if inline and inline.data:
                    await ws.send_json({
                        "type": "audio",
                        "data": base64.b64encode(inline.data).decode("ascii"),
                    })
                text = getattr(part, "text", None)
                if text:
                    await ws.send_json({
                        "type": "transcript",
                        "role": "model",
                        "text": text,
                    })
        if getattr(sc, "turn_complete", False):
            await ws.send_json({"type": "turn_complete"})

    tc = getattr(response, "tool_call", None)
    if tc and tc.function_calls:
        responses = []
        for call in tc.function_calls:
            await ws.send_json({
                "type": "tool_call",
                "name": call.name,
                "args": dict(call.args or {}),
            })
            result = await _execute_tool(call)
            responses.append(types.FunctionResponse(
                id=call.id, name=call.name, response=result,
            ))
        await _send_tool_responses(session, responses)


async def _execute_tool(call) -> dict:
    fn = tools.DISPATCH.get(call.name)
    if not fn:
        return {"error": f"Unknown tool {call.name}"}
    try:
        args = dict(call.args or {})
        return await fn(**args)
    except Exception as e:
        return {"error": str(e)}


@app.websocket("/ws/live")
async def ws_live(ws: WebSocket):
    await ws.accept()
    if not API_KEY:
        await ws.send_json({"type": "error", "message": "GEMINI_API_KEY not set on server"})
        await ws.close()
        return

    # First message must be a "start" with game_id.
    try:
        first = await ws.receive_json()
    except WebSocketDisconnect:
        return
    if first.get("type") != "start":
        await ws.send_json({"type": "error", "message": "expected start message"})
        await ws.close()
        return

    game = games.get(first.get("game_id") or games.DEFAULT_GAME_ID) or games.GAMES[0]
    config = _build_config(game)
    client = genai.Client(api_key=API_KEY)

    try:
        async with client.aio.live.connect(model=MODEL, config=config) as session:
            await ws.send_json({"type": "ready", "game": game})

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
                    await _process_server_message(session, response, ws)

            await asyncio.gather(pump_client_to_gemini(), pump_gemini_to_client())
    except WebSocketDisconnect:
        pass
    except Exception as e:
        try:
            await ws.send_json({"type": "error", "message": str(e)})
        except Exception:
            pass
    finally:
        try:
            await ws.close()
        except Exception:
            pass
