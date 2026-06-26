"""Inmarket sports cockpit — LangChain agent with Gemini + MCP tools, SSE streaming."""
import json
import logging
import os
import re
from collections.abc import AsyncIterator

from langchain.agents import create_agent
from langchain_core.messages import HumanMessage
from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI

from prompts import build_system_prompt
from live_context import prefetch_live_snapshot

logger = logging.getLogger(__name__)


def _friendly_agent_error(exc: Exception) -> str:
    message = str(exc)
    if "RESOURCE_EXHAUSTED" in message or "429" in message:
        retry = re.search(r"retry in ([0-9.]+)s", message, re.I)
        wait = f" Try again in {int(float(retry.group(1)))}s." if retry else ""
        return (
            "Bud hit the Gemini API rate limit for this key."
            f"{wait} Check billing or switch GEMINI_AGENT_MODEL in .env."
        )
    if "API key" in message or "API_KEY" in message:
        return "Gemini API key is missing or invalid. Set GEMINI_API_KEY in .env."
    return f"Bud could not reach the agent backend: {message[:240]}"


def build_agent(tools: list[BaseTool], system_prompt: str):
    llm = ChatGoogleGenerativeAI(
        model=os.getenv("GEMINI_AGENT_MODEL", "gemini-2.0-flash"),
        google_api_key=os.environ.get("GEMINI_API_KEY", ""),
        temperature=0.2,
    )
    return create_agent(llm, tools, system_prompt=system_prompt)


async def stream_agent_response(
    tools: list[BaseTool],
    game: dict,
    message: str,
) -> AsyncIterator[str]:
    """Yield SSE-formatted lines from the LangChain agent run."""
    yield f"data: {json.dumps({'type': 'status', 'text': 'Checking live data…'})}\n\n"

    try:
        live_snapshot = await prefetch_live_snapshot(tools, game)
        system_prompt = build_system_prompt(game, live_snapshot=live_snapshot or None)
        agent = build_agent(tools, system_prompt)

        input_messages = {"messages": [HumanMessage(content=message)]}
        seen_tool_calls: set[str] = set()
        sent_token = False

        async for event in agent.astream_events(input_messages, version="v2"):
            kind = event.get("event")
            data = event.get("data", {})
            name = event.get("name", "")

            if kind == "on_tool_start":
                run_id = event.get("run_id", name)
                if run_id in seen_tool_calls:
                    continue
                seen_tool_calls.add(run_id)
                tool_input = data.get("input", {})
                payload = {
                    "type": "tool_call",
                    "name": name,
                    "args": tool_input if isinstance(tool_input, dict) else {"input": tool_input},
                }
                yield f"data: {json.dumps(payload)}\n\n"

            elif kind == "on_tool_end":
                output = data.get("output")
                if hasattr(output, "content"):
                    output = output.content
                elif isinstance(output, dict) and "content" in output:
                    output = output["content"]
                elif not isinstance(output, str):
                    output = str(output)
                payload = {
                    "type": "tool_result",
                    "name": name,
                    "output": output,
                }
                yield f"data: {json.dumps(payload)}\n\n"

            elif kind == "on_chat_model_stream":
                chunk = data.get("chunk")
                if chunk is None:
                    continue
                content = getattr(chunk, "content", None)
                if not content:
                    continue
                if isinstance(content, list):
                    text = "".join(
                        block.get("text", "") if isinstance(block, dict) else str(block)
                        for block in content
                    )
                else:
                    text = str(content)
                if text:
                    sent_token = True
                    payload = {"type": "token", "text": text}
                    yield f"data: {json.dumps(payload)}\n\n"

        if not sent_token and not seen_tool_calls:
            yield f"data: {json.dumps({'type': 'error', 'text': 'Bud did not get a response from Gemini. Check API quota or model settings.'})}\n\n"
    except Exception as exc:
        logger.exception("Agent stream failed")
        yield f"data: {json.dumps({'type': 'error', 'text': _friendly_agent_error(exc)})}\n\n"

    yield f"data: {json.dumps({'type': 'done'})}\n\n"
