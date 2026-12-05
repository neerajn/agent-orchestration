#!/usr/bin/env python3
"""Token usage status line for Claude Code.

Claude Code runs this after each turn, passes session JSON on stdin and shows
the first line of stdout at the bottom of the terminal.

  python3 bin/statusline.py --install     add it to ~/.claude/settings.json
  python3 bin/statusline.py --uninstall   remove it again
  python3 bin/statusline.py --demo FILE   render for a transcript file

Example line:
  opus-5-5 | ctx 84k 42% | main 1.2M | sub 310k (haiku 81% sonnet 19%) | cache 93% | ~$3.10 | route:context
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.usage import (STATE_DIR, Totals, fmt_tokens, load_prices,  # noqa: E402
                       parse_transcript, subagent_files)

SETTINGS = Path(os.path.expanduser("~/.claude/settings.json"))
DIM, RESET = "\033[2m", "\033[0m"
GREEN, YELLOW, RED = "\033[32m", "\033[33m", "\033[31m"


def colour_for(pct: float) -> str:
    return GREEN if pct < 50 else YELLOW if pct < 75 else RED


def short_model(name: str) -> str:
    return (name or "?").replace("claude-", "")


def render(data: dict) -> str:
    transcript = data.get("transcript_path") or ""
    prices = load_prices()
    model = data.get("model") or {}
    model_name = model.get("id") or model.get("display_name") or "" if isinstance(model, dict) else str(model)

    counted: set = set()
    main = parse_transcript(transcript, counted=counted) if transcript else None
    sub_by_tier: dict = {}
    for f in subagent_files(transcript) if transcript else []:
        for tier, t in parse_transcript(f, counted=counted).by_tier.items():
            sub_by_tier.setdefault(tier, Totals()).merge(t)

    parts = [short_model(model_name or (main.last_model if main else ""))]

    # Context: prefer what Claude Code reports, fall back to the last request.
    cw = data.get("context_window") or {}
    ctx_tokens = main.last_context if main else 0
    pct = cw.get("used_percentage")
    size = cw.get("context_window_size")
    if pct is None and size and ctx_tokens:
        pct = 100.0 * ctx_tokens / size
    if ctx_tokens or pct is not None:
        seg = f"ctx {fmt_tokens(ctx_tokens)}" if ctx_tokens else "ctx"
        if pct is not None:
            seg += f" {colour_for(pct)}{pct:.0f}%{RESET}"
        parts.append(seg)

    cost = 0.0
    all_totals = Totals()
    if main:
        m = main.all()
        all_totals.merge(m)
        cost += sum(t.cost(tier, prices) for tier, t in main.by_tier.items())
        parts.append(f"main {fmt_tokens(m.total)} {DIM}(out {fmt_tokens(m.output)}){RESET}")
    if sub_by_tier:
        sub_total = sum(t.total for t in sub_by_tier.values())
        split = " ".join(
            f"{tier} {100 * t.total / sub_total:.0f}%"
            for tier, t in sorted(sub_by_tier.items(), key=lambda kv: -kv[1].total))
        parts.append(f"sub {fmt_tokens(sub_total)} {DIM}({split}){RESET}")
        for tier, t in sub_by_tier.items():
            all_totals.merge(t)
            cost += t.cost(tier, prices)
    if all_totals.prompt:
        hit = 100 * all_totals.cache_hit
        # A low cache-hit rate is the bad direction, so invert for colouring.
        parts.append(f"cache {colour_for(100 - hit)}{hit:.0f}%{RESET}")

    reported = (data.get("cost") or {}).get("total_cost_usd")
    if reported is not None:
        parts.append(f"${reported:.2f}")
    elif cost:
        parts.append(f"~${cost:.2f}")

    try:
        parts.append(f"route:{(STATE_DIR / 'profile').read_text().strip() or 'context'}")
    except OSError:
        pass
    return " | ".join(parts)


def install(force: bool) -> int:
    command = f"python3 {Path(__file__).resolve()}"
    settings = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}
    existing = settings.get("statusLine")
    if existing and existing.get("command") != command and not force:
        print(f"A different status line is already configured:\n  {existing}\n"
              "Re-run with --install --force to replace it.")
        return 1
    if SETTINGS.exists():
        backup = SETTINGS.with_name(f"settings.json.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(SETTINGS, backup)
        print(f"Backup: {backup}")
    settings["statusLine"] = {"type": "command", "command": command}
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n")
    print(f"Status line installed: {command}\nIt appears after the next turn.")
    return 0


def uninstall() -> int:
    settings = json.loads(SETTINGS.read_text())
    if settings.pop("statusLine", None) is None:
        print("No status line configured.")
        return 0
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n")
    print("Status line removed.")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if "--install" in args:
        return install("--force" in args)
    if "--uninstall" in args:
        return uninstall()
    if "--demo" in args:
        print(render({"transcript_path": args[args.index("--demo") + 1]}))
        return 0
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
        # Keep the last input so the fields Claude Code sends can be inspected.
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        (STATE_DIR / "statusline-last-input.json").write_text(raw)
        print(render(data))
    except Exception as e:  # never break the terminal over a status line
        print(f"model-router status line error: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
