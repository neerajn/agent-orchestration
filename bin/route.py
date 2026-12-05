#!/usr/bin/env python3
"""Show or change the model-router profile.

  route.py status                 current profile, table, escalation state
  route.py context|quality|speed  switch profile
  route.py reset                  clear escalation overrides and history
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import routes  # noqa: E402


def status() -> None:
    t = routes.table()
    prof = routes.profile(t)
    overrides = routes.read_json("overrides.json", {})
    history = routes.read_json("history.json", {})
    print(f"Profile: {routes.profile_name()}")
    print(f"Read guard: {prof['read_max_lines'] or 'no'} line limit, {prof['read_max_bytes'] // 1024} KB; "
          f"command output trimmed above {prof['compress_lines']} lines\n")
    print(f"{'Job':<13}{'Model':<8}{'Effort':<8}{'Default':<9}{'Recent misses':<15}Purpose")
    for job, e in t["jobs"].items():
        runs = history.get(job, [])
        miss = f"{runs.count('miss')}/{len(runs)}" if runs else "-"
        now = routes.model_for(job, t)
        mark = " (raised)" if job in overrides else ""
        print(f"{job:<13}{now:<8}{e['effort']:<8}{e['model']:<9}{miss:<15}{e['purpose']}{mark}")


def main() -> int:
    arg = (sys.argv[1:] or ["status"])[0].strip().lower()
    if arg in routes.PROFILES:
        routes.STATE_DIR.mkdir(parents=True, exist_ok=True)
        (routes.STATE_DIR / "profile").write_text(arg + "\n")
        print(f"Switched to the {arg} profile.\n")
        status()
    elif arg == "reset":
        for name in ("overrides.json", "history.json", "tickets.json"):
            routes.write_json(name, {})
        print("Escalation overrides and history cleared.\n")
        status()
    elif arg == "status":
        status()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
