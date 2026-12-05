# Decisions

Answers are recorded verbatim, with the date they were given.

## 2026-12-05

| Question | Answer |
|---|---|
| Scope | "Claude Code + other CLIs" |
| Enforcement | "Nudge via hooks (Recommended)" |
| Priority | "main context kept clean, but be able to be keep quality floor and speed. we need a way to automatically adjust this." |
| Packaging | "Plugin built in this folder (Recommended)" |
| Auto-adjust | "Escalate on failure + profiles (Recommended)" |
| Other runners | "Ollama (local), lm studio" |
| Data policy | "Opt-in per project (Recommended)" |
| Main model | "opusplan" |
| Read nudge | "Deny once, retry passes (Recommended)" |
| Output filter | "Own small compressor (Recommended)" |
| Local worker | "CLI script (Recommended)" |
| Audience | "Personal first (Recommended)" |

Additional requests during the build:

- "add a script py to configure give token usage stats in the bottom" -> `bin/statusline.py`
- "and a weekly summary with points of improvement." -> `bin/weekly_report.py`
