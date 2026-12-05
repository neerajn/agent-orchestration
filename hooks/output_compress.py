#!/usr/bin/env python3
"""PostToolUse on Bash: trim long command output before the model sees it.

Plain code, no model. Keeps every line that looks like an error with a little
context, the head and the tail, saves the full text to a file and says where.
"""
import hashlib
import re
import time

from _common import run
from lib import routes

# Lines that must survive compression.
# TODO(you): tune this for your Java / Gradle / Kotlin output. It decides what
# the main model gets to see from a failing build, so it is worth 5 minutes.
KEEP = re.compile(
    r"error|exception|fail(ed|ure|ing)?\b|fatal|panic|traceback|caused by|"
    r"^\s+at [\w.$<>]+\(|^\s*File \".*\", line \d+|"
    r"BUILD (SUCCESSFUL|FAILED)|Tests run:|\d+ (passed|failed|errors?|skipped)|"
    r"^e: |^w: .*deprecat|warning: unresolved|cannot find symbol|unresolved reference",
    re.IGNORECASE)


def keep_line(line: str) -> bool:
    return bool(KEEP.search(line))


def compress(text: str, cfg: dict) -> tuple:
    lines = text.splitlines()
    n = len(lines)
    keep = set(range(min(cfg["head_lines"], n))) | set(range(max(0, n - cfg["tail_lines"]), n))
    c = cfg["context_lines"]
    budget = cfg["max_kept_lines"]
    matched = dropped = 0
    for i, line in enumerate(lines):
        if keep_line(line):
            matched += 1
            if len(keep) >= budget:
                dropped += 1  # hundreds of errors: the first ones and the tail tell the story
                continue
            keep.update(range(max(0, i - c), min(n, i + c + 1)))
    out, prev = [], -1
    for i in sorted(keep):
        if i != prev + 1:
            out.append(f"[... {i - prev - 1} lines omitted ...]")
        out.append(lines[i])
        prev = i
    if prev != n - 1:
        out.append(f"[... {n - 1 - prev} lines omitted ...]")
    return "\n".join(out), n, len(keep), matched, dropped


def handle(data: dict):
    resp = data.get("tool_response")
    if not isinstance(resp, dict) or resp.get("isImage"):
        return None
    stdout = resp.get("stdout")
    if not isinstance(stdout, str):
        return None
    t = routes.table()
    cfg = t["compressor"]
    if routes.job_name(data.get("agent_type")) in cfg["skip_agents"]:
        return None  # readers asked for this output on purpose

    # Above about 30,000 characters Claude Code has already cut stdout, saved
    # the full text to a file and will show the model only a short preview.
    # Work from the full text, and return a result without the persisted-output
    # fields so the trimmed version is shown inline instead of that preview.
    full_path = resp.get("persistedOutputPath")
    if full_path:
        try:
            with open(full_path, errors="replace") as f:
                stdout = f.read()
        except OSError:
            return None

    threshold = routes.profile(t)["compress_lines"]
    if stdout.count("\n") + 1 <= threshold:
        return None
    short, total, kept, matched, dropped = compress(stdout, cfg)
    if kept >= total * 0.8:
        return None  # not worth it

    if not full_path:
        raw_dir = routes.STATE_DIR / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        full_path = raw_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{hashlib.sha1(stdout.encode()).hexdigest()[:8]}.txt"
        full_path.write_text(stdout)
    more = f", {dropped} further matching lines not shown" if dropped else ""
    note = (f"\n[model-router: showing {kept} of {total} lines ({matched} matched error patterns{more}). "
            f"Full output: {full_path} . Read a slice with offset/limit or send it to the log-reader agent.]")
    command = (data.get("tool_input") or {}).get("command", "")
    routes.log("compress", command=command[:120], lines=total, kept=kept, raw=str(full_path))
    new = {k: v for k, v in resp.items() if k not in ("persistedOutputPath", "persistedOutputSize")}
    new["stdout"] = short + note
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": new}}


if __name__ == "__main__":
    run(handle)
