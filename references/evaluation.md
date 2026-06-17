# Skill Evaluation

Three private, disposable GitHub repositories were used on June 17, 2026.
Fresh Codex agents received application tasks without being told to use
Handover. Independent antagonistic agents then scored the resulting ledgers
from 0 to 2 on coverage, precision, timing, evidence, cross-writer context
consumption, and code linkage.

| Trial | Shape | Result | Antagonistic score |
| --- | --- | --- | --- |
| 1 | one builder | The skill triggered implicitly and attached valid trailers, but bundled decisions, retained a stale plan, and overclaimed compatibility. | coverage 1, precision 1, timing 1, evidence 1, linkage 2 |
| 2 | two sibling builders plus an integrator | Thirteen events formed one valid shared chain, but one writer never consumed a concurrent surcharge specification. | coverage 1, precision 1, timing 1, evidence 1, cross-writer 1, linkage 2 |
| 3 | seeded invariant, concurrent injected review risk, one builder | The builder discovered the concurrent risk and preserved the behavior, but only after editing; ancestry alone still looked more meaningful than it was, and the risk remained formally unresolved. | coverage 2, precision 1, timing 1, evidence 1, cross-writer 1, linkage 2 |

## Iteration Outcome

The initial 238-word skill reliably triggered, but asked the agent to do too
much interpretation while writing. Successive versions added startup reading
and then removed redundant prose. The final skill remains under 200 words.

The CLI now enforces the lesson that prompting could not:

- `start --remote origin` creates or fetches the ledger and shows recent events.
- `append --remote origin` refuses to write over unseen remote events, preserves
  the local ref, and prints the events and exact head that require review.
- the agent retries with `--reviewed-head <head>` after reconciling overlap.
- `--resolves <event-id> --resolution <disposition>` records typed semantic
  acknowledgment separately from Git parentage.
- unknown IDs and missing dispositions are rejected before append; cross-unit
  resolutions remain allowed because architecture and shared risks can overlap
  implementation units.
- deterministic review output keeps resolutions inspectable and only clears a
  test failure through an explicit resolution.

A final antagonistic protocol audit found that the earlier implementation could
discard local-only events, accept invalid resolution IDs, treat one failed
append as sufficient review, hide ceremonial resolutions, implicitly clear
test failures, and omit assumptions from review output. Those paths now have
deterministic checks and regression tests.

A second audit then found a post-push local-ref race, a read-command bypass of
the review barrier, an invalid same-unit restriction, and truncated startup
context. Local ref changes now use expected-old comparisons, only `start` may
advance a lagging local ref during a read, every unseen startup event is
displayed, and cross-unit resolutions remain visible for human verification.

This does not prove that an agent's resolution is truthful. It makes the claim
inspectable so a review agent can compare it with the pinned diff and evidence.

The disposable repositories were left private, archived, and labeled safe to
delete after the measurements were captured. Their local clones and temporary
installed skill were removed. The active GitHub credential lacked the separate
`delete_repo` OAuth scope required for permanent deletion.
