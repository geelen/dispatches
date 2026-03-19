---
name: dispatches
description: Use this skill in repositories that maintain `.agents/dispatches/<date>-<branch>.md` as the canonical chronological record of session intent, imported plans, and branch-level interpretation.
---

# Dispatches

Repositories using this skill keep `.agents/dispatches` instead of standalone plan files.
This skill is the authoritative source for how dispatches work; repo-level instructions such as `AGENTS.md` and `CLAUDE.md` should point here instead of duplicating the rules.

## When to use this skill

Use this skill at the start of every session in a repository that uses `.agents/dispatches`.
Also use it whenever the user brings in plan documents or asks for new planning artifacts.

## Workflow

1. Determine today's date and the current git branch.
2. Ensure `.agents/dispatches/<YYYY-MM-DD>-<branch>.md` exists.
3. At the top of that file, maintain an `## Editor's Note` that explains:
   - what this session is trying to do
   - what changed since the previous dispatch
   - what relevant repo-level movement happened since the previous dispatch, even if there was no active development on this branch
   - whether this entry supersedes or refines earlier thinking
4. Write the note like a concise captain's log: it should put the work in context, not mirror the diff.
5. If commits happen during the session, update the dispatch so the intent behind the work stays in sync with the branch.

## Bootstrapping or migration

When a repository first adopts dispatches, or when older plan files need to be absorbed:

- reconstruct prior sessions from the original file timestamps and branch context when possible
- create one dispatch file per meaningful day and branch, even if the current chat thread spans multiple days
- fold the full contents of legacy plan or diary documents into the matching dispatch entries
- remove the standalone source documents after their contents have been captured

## Imported plans

If the user supplies plan documents or asks you to create plan documents:

- fold the full contents into the current day's dispatch
- label each embedded document clearly
- remove the standalone plan files from the repository afterward

Do not leave stray plan files in the repo once they have been captured in the dispatch.

## Tone and scope

- be concise
- explain how to interpret the session, not every code edit
- mention relevant repo-level changes since the previous entry, such as merged PRs, version bumps, new constraints, or other passive movement on the base branch
- if a later session changes direction, say so explicitly in the newer dispatch

## Repository expectations

- `.agents/dispatches` is the historical record
- dispatch files are chronological and branch-scoped
- multiple days in one chat thread still produce multiple dispatch files
