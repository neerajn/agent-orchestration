---
name: usage-week
description: Weekly Claude Code token usage summary by model and project, with points of improvement. Use as /usage-week [days].
argument-hint: [days]
disable-model-invocation: true
---
Run this command, using the number in "$ARGUMENTS" as the day count, or 7 if none was given:

```
python3 "${CLAUDE_SKILL_DIR}/../../bin/weekly_report.py" --days <days>
```

Show the report as is. Then add at most three sentences on which point of improvement would save the most.
