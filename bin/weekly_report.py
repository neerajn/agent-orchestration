#!/usr/bin/env python3
"""Weekly Claude Code usage summary with points of improvement.

  python3 bin/weekly_report.py              last 7 days, printed and saved
  python3 bin/weekly_report.py --days 14    another window
  python3 bin/weekly_report.py --no-save    print only

Reports are saved to ~/.claude/model-router/reports/week-YYYY-MM-DD.md.
Costs are estimates from routing/prices.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib.usage import (PROJECTS_DIR, STATE_DIR, Totals, fmt_tokens,  # noqa: E402
                       load_prices, parse_transcript)

# Thresholds for the improvement rules. Tune these to your own working style.
BIG_RESULT_CHARS = 20_000        # a tool result this large in the main thread (~5k tokens)
TOP_TIER_SHARE = 0.70            # share of cost on fable + opus that triggers a note
SUBAGENT_TOP_TIER_SHARE = 0.30   # share of subagent tokens on fable + opus
LOW_CACHE_HIT = 0.80
LARGE_CONTEXT = 150_000          # peak prompt size that marks a session as "long"
THINKING_SHARE = 0.40            # thinking tokens as a share of output
TOP_TIERS = ("fable", "opus")


def collect(days: int):
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    since_iso = since.strftime("%Y-%m-%dT%H:%M:%S")
    cutoff = since.timestamp()
    main_by_tier: dict = defaultdict(Totals)
    sub_by_tier: dict = defaultdict(Totals)
    by_project: dict = defaultdict(lambda: [Totals(), 0.0])
    big = Counter()
    big_chars = Counter()
    sessions = long_sessions = 0
    peaks = []
    prices = load_prices()
    counted: set = set()
    names: dict = {}  # project directory -> readable name, taken from a main session's cwd
    recent = []
    for path in PROJECTS_DIR.glob("*/**/*.jsonl"):
        try:
            if path.stat().st_mtime >= cutoff:
                recent.append(path)
        except OSError:
            continue
    # Main sessions first: they name the project, and they own any response a
    # forked subagent later copied.
    recent.sort(key=lambda p: ("subagents" in p.parts, str(p)))
    for path in recent:
        is_sub = "subagents" in path.parts
        st = parse_transcript(path, since_iso, 0 if is_sub else BIG_RESULT_CHARS, counted)
        if not st.by_tier:
            continue
        pdir = path.relative_to(PROJECTS_DIR).parts[0]
        if not is_sub and st.cwd:
            names.setdefault(pdir, os.path.basename(st.cwd))
        project = names.get(pdir, pdir)
        for tier, t in st.by_tier.items():
            (sub_by_tier if is_sub else main_by_tier)[tier].merge(t)
            by_project[project][0].merge(t)
            by_project[project][1] += t.cost(tier, prices)
        if not is_sub:
            sessions += 1
            peaks.append(st.peak_context)
            long_sessions += st.peak_context >= LARGE_CONTEXT
            for chars, tool in st.big_results:
                big[tool] += 1
                big_chars[tool] += chars
    return dict(since=since, prices=prices, main=main_by_tier, sub=sub_by_tier,
                projects=by_project, big=big, big_chars=big_chars, sessions=sessions,
                long_sessions=long_sessions, peaks=peaks)


def improvements(d: dict) -> list:
    prices, main, sub = d["prices"], d["main"], d["sub"]
    cost = lambda group: {t: v.cost(t, prices) for t, v in group.items()}  # noqa: E731
    main_cost, sub_cost = cost(main), cost(sub)
    total_cost = sum(main_cost.values()) + sum(sub_cost.values())
    tips = []
    if not total_cost:
        return tips

    top = sum(c for t, c in list(main_cost.items()) + list(sub_cost.items()) if t in TOP_TIERS)
    if top / total_cost >= TOP_TIER_SHARE:
        tips.append(
            f"{100 * top / total_cost:.0f}% of estimated cost was on Fable/Opus. Send search, log "
            "reading and test runs to the Haiku agents, and planned code edits to the Sonnet implementer.")

    sub_total = sum(v.total for v in sub.values())
    sub_top = sum(v.total for t, v in sub.items() if t in TOP_TIERS)
    if sub_total and sub_top / sub_total >= SUBAGENT_TOP_TIER_SHARE:
        tips.append(
            f"{100 * sub_top / sub_total:.0f}% of subagent tokens ({fmt_tokens(sub_top)}) ran on Fable/Opus. "
            "Agents with no `model:` inherit the main model; pin them, and override `Explore` with haiku.")

    all_main = Totals()
    for v in main.values():
        all_main.merge(v)
    if all_main.prompt and all_main.cache_hit < LOW_CACHE_HIT:
        tips.append(
            f"Main-thread cache hit rate was {100 * all_main.cache_hit:.0f}%. Cache is lost when the model "
            "changes mid-session (/model, plan-mode toggles under opusplan) or a session sits idle. "
            "Delegate side jobs to subagents instead of switching model.")

    if d["big"]:
        n = sum(d["big"].values())
        chars = sum(d["big_chars"].values())
        worst = ", ".join(f"{tool} x{c}" for tool, c in d["big"].most_common(3))
        tips.append(
            f"{n} tool results over {BIG_RESULT_CHARS // 1000}k characters landed in the main context "
            f"(about {fmt_tokens(chars / 4)} tokens; {worst}). Route large reads to log-reader / "
            "file-reader and let the output compressor trim command output.")

    if d["sessions"] and d["long_sessions"]:
        tips.append(
            f"{d['long_sessions']} of {d['sessions']} sessions passed {fmt_tokens(LARGE_CONTEXT)} tokens of "
            "context. Use /clear between unrelated tasks and compact earlier; every later turn re-reads that context.")

    all_out = sum(v.output for v in list(main.values()) + list(sub.values()))
    all_think = sum(v.thinking for v in list(main.values()) + list(sub.values()))
    if all_out and all_think / all_out >= THINKING_SHARE:
        tips.append(
            f"Thinking was {100 * all_think / all_out:.0f}% of output tokens. Lower effort "
            "(/effort low or medium) for mechanical work; thinking is billed as output.")

    haiku = sum(v.total for g in (main, sub) for t, v in g.items() if t == "haiku")
    grand = sum(v.total for g in (main, sub) for v in g.values())
    if grand and haiku / grand < 0.05:
        tips.append(
            f"Haiku handled only {100 * haiku / grand:.1f}% of tokens. Cheap readers and runners are barely "
            "being used; check that the nudge hooks are active.")
    return tips


def render(d: dict, days: int) -> str:
    prices = d["prices"]
    out = [f"# Claude Code usage: {d['since']:%Y-%m-%d} to {dt.datetime.now():%Y-%m-%d} ({days} days)", ""]
    rows, total_cost, total_tok = [], 0.0, 0
    for where, group in (("main", d["main"]), ("subagents", d["sub"])):
        for tier, t in sorted(group.items(), key=lambda kv: -kv[1].cost(kv[0], prices)):
            c = t.cost(tier, prices)
            total_cost += c
            total_tok += t.total
            rows.append((where, tier, t, c))
    if not rows:
        return out[0] + "\n\nNo usage found in this window.\n"
    out += [f"Sessions: {d['sessions']}. Tokens: {fmt_tokens(total_tok)}. Estimated cost: ${total_cost:.2f}.", "",
            "## By model", "",
            "| Where | Model | Requests | Fresh input | Cache read | Cache write | Output | Cache hit | Est. cost | Share |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for where, tier, t, c in rows:
        share = 100 * c / total_cost if total_cost else 0
        out.append(f"| {where} | {tier} | {t.requests} | {fmt_tokens(t.input)} | {fmt_tokens(t.cache_read)} | "
                   f"{fmt_tokens(t.cache_write)} | {fmt_tokens(t.output)} | {100 * t.cache_hit:.0f}% | "
                   f"${c:.2f} | {share:.0f}% |")
    out += ["", "## Top projects", "", "| Project | Tokens | Est. cost |", "|---|---:|---:|"]
    for name, (t, c) in sorted(d["projects"].items(), key=lambda kv: -kv[1][1])[:8]:
        out.append(f"| {name} | {fmt_tokens(t.total)} | ${c:.2f} |")
    if d["peaks"]:
        peaks = sorted(d["peaks"])
        out += ["", f"Peak context per session: median {fmt_tokens(peaks[len(peaks) // 2])}, "
                    f"largest {fmt_tokens(peaks[-1])}."]
    out += ["", "## Points of improvement", ""]
    tips = improvements(d)
    out += [f"{i}. {tip}" for i, tip in enumerate(tips, 1)] or ["Nothing crossed a threshold this week."]
    out += ["", "_Costs are estimates from routing/prices.json; on a subscription they are notional._", ""]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()
    report = render(collect(a.days), a.days)
    print(report)
    if not a.no_save:
        out_dir = STATE_DIR / "reports"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"week-{dt.date.today():%Y-%m-%d}.md"
        path.write_text(report)
        print(f"Saved: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
