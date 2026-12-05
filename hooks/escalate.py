#!/usr/bin/env python3
"""PostToolUse on Agent: escalate when a cheap agent says it fell short.

Routed agents end with "STATUS: ok | unsure | failed". On unsure or failed the
main model is told to retry one tier up, and a one-shot ticket lets the router
allow it. Repeated misses raise the job's default tier until it runs clean.
"""
import json
import re
import time

from _common import run
from lib import routes

STATUS = re.compile(r"STATUS:\s*\**\s*(ok|unsure|failed)\b", re.IGNORECASE)


def should_escalate(history: list, cfg: dict) -> bool:
    """Should this job's default tier be raised?

    history is the job's most recent outcomes, oldest first, each "ok" or "miss".
    TODO(you): this is your policy. The default raises the tier after
    `threshold` misses within the last `window` runs. You might prefer a rate
    ("more than 30% of runs"), or to weigh recent misses more heavily.
    """
    recent = history[-cfg["window"]:]
    return recent.count("miss") >= cfg["threshold"]


def handle(data: dict):
    inp = data.get("tool_input") or {}
    job = routes.job_name(inp.get("subagent_type"))
    t = routes.table()
    if job not in t["jobs"]:
        return None
    found = STATUS.findall(json.dumps(data.get("tool_response"), default=str))
    if not found:
        return None  # background launch or an agent that does not report status
    status = found[-1].lower()
    cfg, order = t["escalation"], t["tier_order"]
    current = routes.model_for(job, t)

    history = routes.read_json("history.json", {})
    runs = (history.get(job, []) + ["ok" if status == "ok" else "miss"])[-cfg["window"]:]
    history[job] = runs
    routes.write_json("history.json", history)
    routes.log("agent_result", job=job, status=status, model=current)

    overrides = routes.read_json("overrides.json", {})
    if status == "ok":
        # A full window of clean runs on the raised tier drops the override.
        if job in overrides and len(runs) >= cfg["window"] and "miss" not in runs:
            del overrides[job]
            routes.write_json("overrides.json", overrides)
            routes.log("override_expired", job=job)
        return None

    up = routes.next_tier(current, order)
    if not up:
        return None  # already on the top tier
    tickets = routes.read_json("tickets.json", {})
    tickets[job] = {"model": up, "expires": time.time() + cfg["ticket_seconds"]}
    routes.write_json("tickets.json", tickets)

    raised = ""
    if should_escalate(runs, cfg) and overrides.get(job, {}).get("model") != up:
        overrides[job] = {"model": up, "since": time.strftime("%Y-%m-%d")}
        routes.write_json("overrides.json", overrides)
        history[job] = []  # start a fresh window on the new tier
        routes.write_json("history.json", history)
        routes.log("override_raised", job=job, model=up)
        raised = f" {job} has missed repeatedly, so its default is now {up}."
    return {"hookSpecificOutput": {
        "hookEventName": "PostToolUse",
        "additionalContext": (
            f"model-router: the {job} agent on {current} reported STATUS: {status}. "
            f"Do not rely on that result. Re-run the same task with the {job} agent and model \"{up}\"."
            + raised),
    }}


if __name__ == "__main__":
    run(handle)
