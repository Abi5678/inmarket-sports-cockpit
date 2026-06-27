# Inmarket Sports Cockpit

Voice-first AI sports companion. Talk to a live game — ask who's winning, what just happened, how a driver is doing — and get broadcast-quality answers backed by real-time data.

Built with **Gemini 2.0 Flash** (LangChain agent) + **Gemini 2.5 Flash Native Audio** (voice) + **ESPN public API** via an MCP tool layer.

---

## Architecture

```
Browser (Vanilla JS)
  │
  ├── HTTP/SSE  ──▶  FastAPI (agent-backend/)
  │                      │
  │                      ├── LangChain Agent (Gemini 2.0 Flash)
  │                      │       └── MCP Client (stdio)
  │                      │               └── FastMCP Server (mcp-server/)
  │                      │                       ├── ESPN API       (game state, plays, stats)
  │                      │                       ├── Open-Meteo API (stadium weather)
  │                      │                       └── DraftKings API (betting odds, optional)
  │                      │
  └── WebSocket ──▶  Voice Handler (Gemini Live API — bidirectional audio)
```

**Three layers, one job each:**

| Layer | Path | Responsibility |
|---|---|---|
| Frontend | `frontend/` | UI, AudioWorklet 16kHz PCM capture, SSE chat panel |
| Agent Backend | `agent-backend/` | FastAPI, LangChain agent, MCP client, voice WebSocket |
| MCP Server | `mcp-server/` | ESPN/weather/odds wrappers, typed tool contracts |

The MCP server runs as a child process of the backend over stdio. It is never exposed to the internet.

---

## Quickstart

### Prerequisites

- Python 3.11+
- A [Gemini API key](https://aistudio.google.com/app/apikey) (free tier works)

### 1. Clone and set up the environment

```bash
git clone <repo-url>
cd inmarket-sports-cockpit

python3 -m venv .venv
source .venv/bin/activate

pip install -r agent-backend/requirements.txt -r mcp-server/requirements.txt
```

### 2. Configure environment variables

```bash
cp .env.example .env
```

Open `.env` and fill in:

```env
GEMINI_API_KEY=your_key_here          # required
GEMINI_AGENT_MODEL=gemini-2.0-flash   # text agent model
GEMINI_LIVE_MODEL=gemini-2.5-flash-native-audio-latest  # voice model
MCP_SERVER_COMMAND=python3            # or full path to your python binary
```

Optional:

```env
BALLDONTLIE_API_KEY=   # NBA player stats enrichment (free at balldontlie.io)
ODDS_API_KEY=          # The Odds API key for DraftKings odds (free tier available)
```

ESPN and Open-Meteo require no API key.

### 3. Run

```bash
cd agent-backend
uvicorn main:app --reload --port 8000
```

The MCP server starts automatically as a subprocess — you do not need to run it separately.

Open **http://localhost:8000**

---

## API Keys Reference

| Key | Required | Where to get it | Used for |
|---|---|---|---|
| `GEMINI_API_KEY` | Yes | [Google AI Studio](https://aistudio.google.com/app/apikey) | LangChain agent + voice |
| `BALLDONTLIE_API_KEY` | No | [balldontlie.io](https://www.balldontlie.io) | NBA player enrichment |
| `ODDS_API_KEY` | No | [the-odds-api.com](https://the-odds-api.com) | DraftKings live odds |

**Security:** All keys are read from `.env` at startup and never forwarded to the browser. The `.env` file is gitignored.

---

## MCP Tool Reference

The MCP server exposes the following tools to the LangChain agent. Each tool accepts typed Pydantic inputs and returns a **plain English string** (not raw JSON) — this prevents the LLM from hallucinating on unstructured data.

| Tool | Inputs | Returns |
|---|---|---|
| `get_game_state` | `game_id`, `league` | Score, clock, period/status |
| `get_player_stats` | `game_id`, `player_name`, `league` | Box score line + season facts |
| `get_recent_plays` | `game_id`, `league`, `count` | Last N plays or commentary |
| `get_race_state` | `event_id`, `league` | F1 session leader and top 3 |
| `get_session_results` | `event_id`, `session?`, `league` | Full F1 running order |
| `get_driver_result` | `event_id`, `driver_name`, `session?`, `league` | Driver position + team |
| `get_stadium_weather` | `latitude`, `longitude` | Temp, wind, precipitation |
| `get_betting_odds` | `game_id`, `league` | Spread + over/under |
| `switch_game_context` | `league`, `game_id?`, `title_query?` | Switches the active game |
| `create_engagement_hub` | `game_id`, `platform` | Watch party room details |
| `list_game_catalog` | — | All active events by league |

**Why plain text output?** The agent prompt assumes tool output is readable English. If a tool returned raw JSON, the model would occasionally read out field names and brackets verbatim. Plain text strings eliminate that entirely.

**F1 note:** P1–P20 in F1 context means grid/finish position, not a session name. The tool schemas and prompt both enforce this — never pass `session="P4"`.

---

## Prompt Engineering Decisions

The system prompt (`agent-backend/prompts.py`) is where most of the reliability work lives.

**Temporal anchor** — The prompt explicitly states the current year is 2026 and that training memory is stale. Without this, the model occasionally answers from pre-training data and gives wrong team assignments or outdated stats.

**Tool routing rules** — Rather than letting the model decide which tool to call from scratch each time, the prompt specifies the mapping: weather questions → `get_stadium_weather`, recent events → `get_recent_plays`, etc. This gets the right tool on the first call and avoids unnecessary multi-hop chains.

**Live snapshot prefetch** — Before the first user turn, the backend calls `get_game_state` (or `get_race_state` for F1) via MCP and injects the result into the system prompt as an authoritative block. This means the agent already has current score context before any question is asked, reducing latency on the first real query.

**Data guardrail** — The prompt instructs Bud to never state a score, position, weather reading, or roster fact from memory. Every hard fact must come from MCP tool output. If MCP returns an error, Bud says it doesn't know — it does not guess.

---

## Project Structure

```
inmarket-sports-cockpit/
├── agent-backend/          # FastAPI + LangChain agent
│   ├── main.py             # FastAPI routes (REST, SSE, WebSocket)
│   ├── agent.py            # LangChain agent, SSE streaming logic
│   ├── prompts.py          # System prompt builder for Bud
│   ├── mcp_client.py       # MCP stdio session manager
│   ├── live_context.py     # Live snapshot prefetch before session start
│   ├── voice_live.py       # Gemini Live bidirectional voice handler
│   ├── espn.py             # Direct ESPN helpers for REST endpoints
│   ├── games.py            # In-memory game index helpers
│   ├── catalog_service.py  # Game catalog aggregation
│   └── requirements.txt
│
├── mcp-server/             # FastMCP tool server (runs as subprocess)
│   ├── server.py           # Tool definitions (@mcp.tool decorators)
│   ├── catalog.py          # League/game catalog builder
│   ├── players.py          # Player stat enrichment
│   ├── racing.py           # F1-specific ESPN data parsing
│   ├── schedule.py         # Upcoming schedule helpers
│   ├── engagement.py       # Watch party hub builder
│   ├── draftkings_odds.py  # DraftKings odds fetcher
│   └── requirements.txt
│
├── frontend/               # Static files served by FastAPI
│   ├── index.html
│   ├── app.js              # Chat UI + game selector + SSE client
│   ├── styles.css
│   └── pcm-worklet.js      # AudioWorklet for 16kHz mic capture
│
├── .env.example            # Environment variable template
└── README.md
```

---

## Supported Leagues

| League | Identifier | Data source |
|---|---|---|
| NBA | `nba` | ESPN |
| NFL | `nfl` | ESPN |
| MLB | `mlb` | ESPN |
| FIFA / World Cup | `fifa` | ESPN |
| Formula 1 | `f1` | ESPN |

League aliases are normalized server-side — "formula 1", "formula one", "soccer", "world cup" all map to the correct identifier.

---

## Deployment

### Docker (recommended for production)

Run the MCP server and agent backend as two containers in the same private network:

```dockerfile
# agent-backend/Dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN pip install -r agent-backend/requirements.txt -r mcp-server/requirements.txt
CMD ["uvicorn", "agent-backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

```yaml
# docker-compose.yml
services:
  backend:
    build: .
    ports:
      - "8000:8000"
    env_file: .env
```

The MCP server starts as a subprocess inside the backend container — no separate service needed unless you want to scale the tool layer independently.

### Cloud Run / Lambda

The agent backend is stateless per request and works well on serverless platforms. Set `--min-instances 1` on Cloud Run to avoid cold-start latency on the first agent call (LangChain initialization takes ~1s).

### Frontend

The `frontend/` directory is static files. Serve it from a CDN (CloudFront, Vercel, etc.) or let FastAPI serve it as it does locally.

---

## Health Check

```bash
curl http://localhost:8000/health
```

## Vercel Live Deployment

```bash
https://inmarket-sports-cockpit.vercel.app
```

```json
{
  "status": "ok",
  "mcp_connected": true,
  "tools": ["get_game_state", "get_player_stats", ...],
  "gemini_configured": true
}
```

If `mcp_connected` is false, check that `MCP_SERVER_COMMAND` in `.env` points to a valid Python binary and that `mcp-server/requirements.txt` is installed.

---

## Development Notes

**Adding a new MCP tool:**
1. Add a Pydantic input model in `mcp-server/server.py`
2. Decorate the function with `@mcp.tool()`
3. Return a plain English string — not a dict or raw JSON
4. Add a routing rule to the system prompt in `agent-backend/prompts.py` so the agent knows when to call it
5. Update the tool reference table in this README

**Adding a new league:**
1. Add the ESPN API path in `mcp-server/catalog.py` → `espn_path()`
2. Add league aliases in `mcp-server/server.py` → `LEAGUE_ALIASES`
3. If the data shape differs from ball sports (like F1 does), add a model flag in `league_model()` and branch the relevant tools

**Changing the agent model:**
Set `GEMINI_AGENT_MODEL` in `.env`. The voice model is separate — set `GEMINI_LIVE_MODEL`. Both default to sensible values in `.env.example`.
