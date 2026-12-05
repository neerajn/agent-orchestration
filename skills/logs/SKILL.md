---
name: logs
description: Read a log file or saved command output on a cheap model and return the errors, root cause and line references. Use as /logs <path> [question].
context: fork
agent: model-router:log-reader
argument-hint: <path> [question]
---
Read this log and report what went wrong: $ARGUMENTS

If no question was given, report the first failure, the root cause, and counts of errors and warnings.
