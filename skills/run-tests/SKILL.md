---
name: run-tests
description: Run a test or build command on a cheap model and return only failures. Use as /run-tests <command>.
context: fork
agent: model-router:runner
argument-hint: <command>
---
Run this and report the result: $ARGUMENTS

If no command was given, find the project's standard test command (gradle, maven, npm, pytest) and run that.
