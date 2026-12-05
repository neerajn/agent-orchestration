#!/usr/bin/env python3
"""PreToolUse on Agent: make the subagent's model match the routing table.

The model Claude passes on an Agent call outranks the agent's own frontmatter,
so without this a cheap agent can be started on an expensive model.
"""
import time

from _common import run
from lib import routes


def handle(data: dict):
    inp = data.get("tool_input") or {}
    job = routes.job_name(inp.get("subagent_type"))
    t = routes.table()
    want = routes.model_for(job, t)
    if not want:
        return None  # not a job we route
    asked = inp.get("model")

    # An escalation ticket lets one retry run on a higher tier than the table says.
    tickets = routes.read_json("tickets.json", {})
    ticket = tickets.get(job)
    if ticket and ticket.get("expires", 0) > time.time():
        want = routes.higher(want, ticket["model"], t["tier_order"])
        del tickets[job]
        routes.write_json("tickets.json", tickets)

    if asked == want:
        return None
    routes.log("route", job=job, asked=asked, model=want, profile=routes.profile_name())
    # No permissionDecision: this hook only changes the model. Whether the
    # agent call may run at all stays with the normal permission rules.
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "updatedInput": {**inp, "model": want},
    }}


if __name__ == "__main__":
    run(handle)
