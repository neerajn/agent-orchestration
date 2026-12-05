---
name: route
description: Show or change the model-router profile. Use as /route status, /route context, /route quality, /route speed or /route reset.
argument-hint: status | context | quality | speed | reset
disable-model-invocation: true
---
Run this command and show its output to the user as is, without commentary:

```
python3 "${CLAUDE_SKILL_DIR}/../../bin/route.py" $ARGUMENTS
```
