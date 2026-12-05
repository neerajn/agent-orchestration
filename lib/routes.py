"""Routing table, profile and runtime state shared by every hook."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = Path(os.environ.get("MODEL_ROUTER_STATE") or os.path.expanduser("~/.claude/model-router"))
PROFILES = ("context", "quality", "speed")
PLUGIN_PREFIX = "model-router:"


def table() -> dict:
    with open(ROOT / "routing" / "routes.json") as f:
        return json.load(f)


def read_json(name: str, default):
    try:
        return json.loads((STATE_DIR / name).read_text())
    except (OSError, ValueError):
        return default


def write_json(name: str, value) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_DIR / (name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2))
    tmp.replace(STATE_DIR / name)


def profile_name() -> str:
    try:
        name = (STATE_DIR / "profile").read_text().strip()
    except OSError:
        name = ""
    return name if name in PROFILES else "context"


def profile(t: dict | None = None) -> dict:
    return (t or table())["profiles"][profile_name()]


def job_name(subagent_type: str | None) -> str:
    """Plugin agents arrive as model-router:log-reader; the table uses log-reader."""
    s = subagent_type or ""
    return s[len(PLUGIN_PREFIX):] if s.startswith(PLUGIN_PREFIX) else s


def higher(a: str, b: str, order: list) -> str:
    """The higher of two tiers; unknown tiers lose."""
    ia = order.index(a) if a in order else -1
    ib = order.index(b) if b in order else -1
    return a if ia >= ib else b


def next_tier(tier: str, order: list) -> str | None:
    i = order.index(tier) if tier in order else -1
    return order[i + 1] if 0 <= i < len(order) - 1 else None


def model_for(job: str, t: dict | None = None) -> str | None:
    """Tier for a job: table default, raised by the profile, raised by escalation overrides."""
    t = t or table()
    entry = t["jobs"].get(job)
    if not entry:
        return None
    order = t["tier_order"]
    tier = entry["model"]
    tier = higher(tier, profile(t)["bump"].get(job, tier), order)
    tier = higher(tier, read_json("overrides.json", {}).get(job, {}).get("model", tier), order)
    return tier


def log(event: str, **fields) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        with open(STATE_DIR / "log.jsonl", "a") as f:
            f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **fields}) + "\n")
    except OSError:
        pass
