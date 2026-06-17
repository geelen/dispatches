# Handover

Handover preserves the review-relevant context that coding agents develop while
they work, without putting that context in the code tree.

Agents append compact, human-reviewable events to a separate Git history:
decisions, assumptions, rejected approaches, discoveries, specification
changes, meaningful failures, test results, environment problems, and review
risks. A custom ref such as `refs/dispatches/v1/pr/123` points to that history.
Code commits link back to it with commit trailers.

This is materialized context, not hidden chain-of-thought. Entries should be
safe to show a reviewer and useful without access to the original transcript.

## Why

Diffs show what changed. Transcripts show everything that happened. Planning
documents show an intended future that may no longer be true.

Agent-built software needs a durable layer between those extremes: enough
provenance to reconstruct intent, evidence, dead ends, and risk, without
forcing every future agent to read a directory of prose files.

The original `dispatches` project made a branch diary canonical. Handover makes
the diary one rendering over a lower-level ledger:

1. Working agents append small ledger events.
2. Tooling compiles events into change units and evidence maps.
3. Humans receive a daily dispatch, PR handover, or review guide tailored to
   the moment.

## Git Model

Each ledger event is a rootless Git commit whose tree contains one
`event.json`. Its parent is the previous ledger commit. A custom ref keeps the
chain reachable while keeping it out of GitHub's branch list.

```text
refs/dispatches/v1/pr/123
                 |
                 v
event C <- event B <- event A

code commit
  Handover-Ref: refs/dispatches/v1/pr/123
  Handover-Head: <event-C-sha>
  Handover-Unit: checkout-validation
```

Custom refs are viable on GitHub. The REST Git database API and `gh api` can
create, read, list, fast-forward, and delete them. Git transport can fetch and
push them. Concurrent writers can use an expected-SHA lease. The prototype
refuses to append over unseen remote events: it displays them without moving
the local ref, then requires the agent to retry with the reported
`--reviewed-head` after reconciling any overlap.

There are important limits: normal clones do not fetch custom refs, branch
protection does not target them, and a custom-ref-only push did not trigger a
normal GitHub Actions `push` workflow in testing. See
[the protocol](references/protocol.md) for the evidence and operational risks.

## Prototype

The prototype is a zero-dependency Python CLI that uses Git plumbing directly.

```bash
python3 scripts/handover.py start \
  --ref refs/dispatches/v1/session/demo \
  --remote origin

python3 scripts/handover.py append \
  --ref refs/dispatches/v1/session/demo \
  --remote origin \
  --type decision \
  --change-unit checkout-validation \
  --summary "Validate discounts in the service layer" \
  --evidence "tests/test_checkout.py::test_discount_floor" \
  --code-ref "src/checkout.py:84"

# If this conclusion resolves an earlier event:
python3 scripts/handover.py append \
  --ref refs/dispatches/v1/session/demo \
  --remote origin \
  --type decision \
  --change-unit checkout-validation \
  --summary "Concurrent review confirmed service-layer validation" \
  --resolves 8df47c7f-6c47-4516-a75f-e5743199ee47 \
  --resolution confirmed

python3 scripts/handover.py attach \
  --ref refs/dispatches/v1/session/demo \
  --remote origin \
  --unit checkout-validation
```

It can start, append, read, verify, attach trailers, and render:

```bash
python3 scripts/handover.py daily --ref <ref> --date 2026-06-17
python3 scripts/handover.py pr --ref <ref>
python3 scripts/handover.py review --ref <ref> --base origin/main
```

`start` is the only remote-aware read command that advances a missing or
lagging local ledger ref, and it prints every unseen event when it does. Other
remote reads stop and direct the agent back through `start`; an append may
advance only with the exact reported `--reviewed-head`.

Examples generated from a real ledger are in [examples](examples). The
repository-wide agent behavior is defined by [SKILL.md](SKILL.md), and the
proposed review-agent contract is in
[references/reviewer.md](references/reviewer.md). The skill's three independent
agent trials and the changes they drove are recorded in
[references/evaluation.md](references/evaluation.md).

## Recommendation

Rename the concept to **Handover**. "Dispatch" remains a useful name for a
daily human rendering, but it is too narrow for the storage protocol.
"Reasoning trace" suggests private chain-of-thought; "provenance ledger" is
accurate but clinical. Handover describes the outcome: one agent leaves enough
structured context for the next agent and the human reviewer.

## Status

This branch is a proof of concept. The Git substrate works, including a
two-clone concurrent append test. Three fresh-agent trials reduced the
always-on skill to under 200 words while improving implicit triggering, commit
linkage, concurrent-context consumption, and explicit resolution. The remaining
product work is production enforcement, retention, and broader measurements of
event quality across repositories and models.
