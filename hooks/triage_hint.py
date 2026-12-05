#!/usr/bin/env python3
"""UserPromptSubmit: one-line routing hint from plain patterns. No model call."""
import re

from _common import run
from lib import routes

RULES = [
    (re.compile(r"\S+\.(log|out|trace)\b", re.I), "log-reader",
     "The prompt names a log file. The log-reader agent can read it and return the errors with line references."),
    (re.compile(r"\b(run|re-?run|execute)\b.{0,30}\b(tests?|build|gradle|mvn|pytest|lint)\b", re.I), "runner",
     "Running tests or a build fits the runner agent, which returns only the failures."),
    (re.compile(r"\b(where (is|are|does)|find (where|all|every)|which files?|locate|usages? of)\b", re.I), "Explore",
     "A code search fits the Explore agent."),
    (re.compile(r"\b(review|audit|critique)\b.{0,40}\b(code|diff|pr|change|design|architecture)\b", re.I), "reviewer",
     "A review fits the read-only reviewer agent."),
    (re.compile(r"\bimplement\b.{0,40}\b(plan|phase|step|task)\b", re.I), "implementer",
     "Implementing a planned task fits the implementer agent."),
]


def handle(data: dict):
    prompt = data.get("prompt") or ""
    if not prompt or prompt.startswith("/") or len(prompt) > 4000:
        return None
    for pattern, job, text in RULES:
        if pattern.search(prompt):
            routes.log("triage_hint", job=job)
            return {"hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": f"model-router hint: {text}",
            }}
    return None


if __name__ == "__main__":
    run(handle)
