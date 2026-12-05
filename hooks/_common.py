"""Boilerplate shared by the hook scripts: read stdin, fail open, emit JSON."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def run(handler) -> None:
    """Call handler(data) and print its result. Any error means "do nothing":
    a broken routing hook must never block or alter a tool call."""
    try:
        raw = sys.stdin.read()
        dump = os.environ.get("MODEL_ROUTER_DEBUG_DIR")  # set to capture real hook inputs
        if dump:
            Path(dump, f"{Path(sys.argv[0]).stem}-{os.getpid()}.json").write_text(raw)
        data = json.loads(raw or "{}")
        out = handler(data)
        if out:
            print(json.dumps(out))
    except Exception as e:  # fail open
        try:
            from lib import routes
            routes.log("hook_error", hook=Path(sys.argv[0]).name, error=repr(e))
        except Exception:
            pass
    sys.exit(0)


def in_subagent(data: dict) -> bool:
    return bool(data.get("agent_id") or data.get("agent_type"))
