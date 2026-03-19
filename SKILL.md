---
name: dispatches
description: Use this skill for implementation sessions that materially change code or other repo artifacts to maintain `.agents/dispatches/<date>-<branch>.md` as the canonical chronological record of intent, context, imported plans, and session-level interpretation.
---

# Daily Dispatches

This repository uses `.agents/dispatches` instead of standalone plan files.
This skill is the authoritative source for how dispatches work in this repository; `AGENTS.md` and `CLAUDE.md` should only point here.

## When to use this skill

Use this skill only for sessions that materially change code or other repository artifacts that should travel with the branch, such as source, tests, config, or durable implementation docs.
Do not use it for pure research, browsing, Q&A, or advisory sessions that leave the codebase unchanged apart from the dispatch itself.
If a session starts as research and later turns into implementation, start using the skill at the point the repo work begins.
Also use it when the user brings in plan documents or asks for planning artifacts that are part of an implementation session.

## Workflow

1. Determine today's date and the current git branch.
2. Ensure `.agents/dispatches/<YYYY-MM-DD>-<branch>.md` exists.
3. At the top of that file, maintain an `## Editor's Note` that explains:
  - what this session is trying to do
  - what changed since the previous dispatch
  - whether this entry supersedes or refines earlier thinking
4. Keep the dispatch focused on intent and interpretation, not a mechanical changelog.
5. If commits happen during the session, update the dispatch so the intent behind the work stays in sync with the branch.
6. Do not create or update a dispatch merely to record research or discussion; the dispatch should reflect substantive repo work.

## Imported plans

If the user supplies plan documents or asks you to create plan documents as part of an implementation session:

- fold the full contents into the current day's dispatch
- label each embedded document clearly
- remove the standalone plan files from the repository afterward

Do not leave stray plan files in the repo once they have been captured in the dispatch.
If the plan is exploratory only and no implementation work is happening, do not create or update a dispatch just to archive it.

## Tone and scope

- Be concise.
- Explain how to interpret the session, not every code edit.
- Mention relevant repo-level changes since the previous entry, such as merged PRs, version bumps, or new constraints.
- If a later session changes direction, say so explicitly in the newer dispatch.

## Repository expectations

- `.agents/dispatches` is the historical record.
- Dispatch files are chronological and branch-scoped.
- Multiple days in one chat thread still produce multiple dispatch files.
