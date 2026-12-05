#!/usr/bin/env python3
"""PreToolUse on Read: nudge large reads towards a cheap reader agent.

The first attempt on a large file is refused with a suggestion. The same read
tried again within the retry window goes through, so a task is never stranded.
"""
import hashlib
import os
import time

from _common import in_subagent, run
from lib import routes

COUNT_LIMIT = 4 * 1024 * 1024  # do not count lines in files larger than this


def count_lines(path: str, size: int) -> int:
    if size > COUNT_LIMIT:
        return size // 80  # estimate
    n, last = 0, b"\n"
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            n += chunk.count(b"\n")
            last = chunk[-1:]
    return n if last == b"\n" else n + 1  # a final line without a newline still counts


def handle(data: dict):
    if in_subagent(data):
        return None  # readers must be able to read
    inp = data.get("tool_input") or {}
    path = inp.get("file_path") or ""
    if not path or inp.get("offset") or inp.get("limit") or inp.get("pages"):
        return None  # a targeted read is already cheap
    t = routes.table()
    g = t["read_guard"]
    ext = os.path.splitext(path)[1].lower()
    if ext in g["skip_extensions"] or not os.path.isfile(path):
        return None
    size = os.path.getsize(path)
    is_log = ext in g["log_extensions"]
    prof = routes.profile(t)
    max_lines = g["log_max_lines"] if is_log else prof["read_max_lines"]
    max_bytes = g["log_max_bytes"] if is_log else prof["read_max_bytes"]
    if size <= max_bytes and (max_lines is None or size < max_lines * 20):
        return None  # cannot exceed either limit
    lines = count_lines(path, size)
    if size <= max_bytes and (max_lines is None or lines <= max_lines):
        return None

    seen = routes.STATE_DIR / "seen"
    seen.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{data.get('session_id')}|{os.path.abspath(path)}".encode()).hexdigest()
    marker = seen / key
    if marker.exists() and time.time() - marker.stat().st_mtime < g["retry_window_seconds"]:
        routes.log("read_retry_allowed", path=path, lines=lines)
        return None
    marker.write_text(path)

    agent = "log-reader" if is_log else "file-reader"
    routes.log("read_nudge", path=path, lines=lines, bytes=size, agent=agent)
    reason = (
        f"model-router: {os.path.basename(path)} is {lines:,} lines ({size // 1024} KB). "
        f"Send it to the {agent} agent with the specific question you need answered, "
        "or read a slice with offset/limit. If you need the whole file in this context, "
        "repeat the same Read and it will go through.")
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason,
    }}


if __name__ == "__main__":
    run(handle)
