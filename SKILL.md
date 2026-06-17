---
name: handover-ledger
description: Maintain the repository's append-only, human-reviewable provenance ledger during every planning, coding, debugging, testing, review, commit, and maintenance task. Use for all work in any repository with this skill installed, regardless of the user's prompt, so decisions and evidence are not lost.
---

# Handover Ledger

Run this skill's `scripts/handover.py` from the repository root.

Start every task with `start --remote origin`; it creates or fetches the ledger
and shows recent events. If `append` reports unseen events, review them, then
retry with its `--reviewed-head` value after reconciling overlap.

Append promptly, one conclusion per event, for accepted plans/spec changes,
assumptions, decisions, rejected approaches, discoveries, non-obvious fixes,
meaningful failures/results, durable environment limits, and review risks.

Use `user_spec_change` for requested behavior. Evidence must already exist:
prefer immutable SHAs, paths, and exact commands/results including tested
versions.

For each overlapping event use
`--resolves <event-id> --resolution <changed|confirmed|no-effect>`.

Before attaching, run `review --base <base>` and correct stale plans, unmapped
files, or unresolved risks. Omit transient failures unless they expose product
risk.

After each code commit run `attach --unit <unit>`; before handoff run `verify`.
Record no secrets or private chain-of-thought.
