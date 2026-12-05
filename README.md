# model-router

A Claude Code plugin that sends each kind of job to the cheapest model that does it well, keeps noisy output out of the main context, and reports token usage.

## What it does

| Piece | File | Behaviour |
|---|---|---|
| Routing table | `routing/routes.json` | Job to model tier, per profile. Tool-neutral JSON. |
| Agent router | `hooks/agent_router.py` | Sets the model on every routed subagent call, including the built-in `Explore`. |
| Read guard | `hooks/read_guard.py` | Refuses a large read once and suggests a reader agent; the same read retried passes. |
| Output compressor | `hooks/output_compress.py` | Trims long command output to error lines, head and tail, with a path to the full text. |
| Escalation | `hooks/escalate.py` | An agent ending with `STATUS: unsure` or `failed` is retried one tier up; repeated misses raise its default. |
| Triage hint | `hooks/triage_hint.py` | Pattern-based one-line hint naming the right agent. No model call. |
| Agents | `agents/` | `log-reader`, `file-reader`, `runner` (haiku), `implementer` (sonnet), `reviewer` (opus). |
| Skills | `skills/` | `/model-router:logs`, `/model-router:run-tests`, `/model-router:route`, `/model-router:usage-week`. |
| Status line | `bin/statusline.py` | Context, main and subagent tokens by model, cache hit rate, estimated cost. |
| Weekly report | `bin/weekly_report.py` | Usage by model and project with points of improvement. |
| Local models | `bin/local-llm` | Ollama or LM Studio for low-stakes digests, only in projects that opt in. |

## Install

```
claude plugin marketplace add /path/to/agent-orchestration
claude plugin install model-router@agent-orchestration
python3 bin/statusline.py --install
```

## Use

```
python3 bin/route.py status            # table, profile, recent misses
python3 bin/route.py quality           # or context / speed / reset
python3 bin/weekly_report.py           # last 7 days
bin/local-llm status                   # local providers and project opt-in
```

Profiles: `context` (default) delegates aggressively; `quality` moves readers and search to sonnet and doubles thresholds; `speed` drops the line limit on reads.

Local models need a project opt-in file, `.claude/model-router.json`:

```json
{"externalProviders": ["ollama", "lmstudio"]}
```

## State

Everything the plugin records lives in `~/.claude/model-router/`: `profile`, `overrides.json`, `history.json`, `log.jsonl`, `raw/` (full outputs) and `reports/`. Deleting the folder resets it.

## Tuning

- `routing/routes.json`: tiers, thresholds, profiles.
- `keep_line` in `hooks/output_compress.py`: which output lines always survive trimming.
- `should_escalate` in `hooks/escalate.py`: when repeated misses raise a job's default tier.
- Thresholds at the top of `bin/weekly_report.py`.

## Test

```
python3 -m venv .venv && .venv/bin/pip install pytest && .venv/bin/pytest -q
```

Every hook fails open: on any error it prints nothing and the tool call proceeds unchanged. Errors are recorded in `log.jsonl` as `hook_error`.
