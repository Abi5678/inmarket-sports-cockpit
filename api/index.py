"""Vercel serverless entry — mounts FastAPI app from agent-backend."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agent-backend"))
sys.path.insert(0, str(ROOT / "mcp-server"))

from main import app  # noqa: E402
