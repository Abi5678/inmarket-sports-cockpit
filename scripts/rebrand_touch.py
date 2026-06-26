#!/usr/bin/env python3
"""Inmarket sports cockpit — batch header touch utility."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "__pycache__", ".git", ".cache", ".claude"}
MARKER = "Inmarket sports cockpit"


def should_touch(path: Path) -> bool:
    return path.is_file() and not (set(path.parts) & SKIP_DIRS)


def touch_file(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return False
    if MARKER in text[:300]:
        return False
    original = text
    if path.suffix == ".py":
        if text.startswith('"""'):
            end = text.find('"""', 3)
            if end != -1:
                inner = text[3:end].strip()
                text = f'"""{MARKER} — {inner}"""' + text[end + 3 :]
        else:
            text = f'"""{MARKER}"""\n\n' + text
    elif path.suffix == ".css":
        text = f"/* {MARKER} */\n" + text
    elif path.suffix == ".js":
        text = f"// {MARKER}\n" + text
    elif path.name == ".gitignore" or path.suffix in {".txt", ".example"}:
        text = f"# {MARKER}\n" + text
    if text != original:
        path.write_text(text, encoding="utf-8")
        return True
    return False


if __name__ == "__main__":
    for path in sorted(ROOT.rglob("*")):
        if should_touch(path) and touch_file(path):
            print(path.relative_to(ROOT))
