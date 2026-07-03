# Dispatches

The diff shows what your agent changed. Nothing records why. Dispatches
captures an agent's intent while it works — the decisions, rejected
approaches, and mid-task discoveries that never survive into the diff and
cannot be honestly reconstructed after the fact — as plain Git history, right
next to the code.

## From prompt to dispatches

You write a prompt:

> Add discount codes to checkout. Order totals must never go negative.

The agent reads the code, weighs where the rule belongs, tries the obvious
fix, and finds an edge case. The visible result is a diff:

```diff
--- a/src/checkout.ts
+++ b/src/checkout.ts
@@ -81,7 +81,7 @@ export function priceOrder(order: Order): Quote {
-  const total = subtotal - discount + shipping;
+  const total = Math.max(subtotal - discount, 0) + shipping;
```

But while it worked, the agent also filed dispatches — one per conclusion, at
the moment each was reached:

```text
decision: clamp discounted totals in the service, not the controller

The controller sees only the request payload; priceOrder has the full
order context needed to enforce the floor.

Dispatch-Unit: checkout-discounts
Dispatch-Code: src/checkout.ts:84
```

```text
rejected: clamping the displayed total in the UI

Hides the invariant instead of enforcing it; any second client would
reintroduce negative totals.

Dispatch-Unit: checkout-discounts
```

```text
discovery: stacked codes drove the total negative

Two 60% codes applied in sequence produced -20 before the clamp. Added a
regression test.

Dispatch-Unit: checkout-discounts
Dispatch-Evidence: tests/checkout.test.ts -> "stacked codes clamp at zero" passes
Dispatch-Code: src/discounts.ts:31
```

The code commit carries trailers pinning the exact dispatch history it was
built from:

```text
Add discount codes to checkout

Dispatch-Ref: refs/dispatches/v1/session/checkout-discounts
Dispatch-Head: 41d2aa7…
Dispatch-Unit: checkout-discounts
```

A reviewer — human or agent — reads the diff and the dispatches together: the
what and the why, cross-referenced and independently checkable.

## The argument

Intent is only available while the agent works. By the time a session ends,
the constraint that forced a design, the approach that failed, and the
requirement discovered halfway through have been compacted away or scrolled
off. A PR description written at the end is a plausible reconstruction, not a
record. So Dispatches makes capture part of the work itself: a small always-on
skill has the agent file each conclusion when it reaches it, backed by
evidence it has actually observed.

Whether an always-on instruction can produce a faithful, reviewable record —
rather than ceremony — is the contested claim at the center of this project.
The evaluation loop in this repository exists to test it, and PRs that
sharpen, extend, or refute it are welcome.

## How it's stored

A dispatch is an ordinary Git commit with the empty tree, chained under a
custom ref. No runtime, package, service, database, or notes files in the
code tree:

```text
refs/dispatches/v1/session/feature
                    |
                    v
dispatch C <- dispatch B <- dispatch A

code commit
  Dispatch-Ref: refs/dispatches/v1/session/feature
  Dispatch-Head: <dispatch-C-sha>
  Dispatch-Unit: checkout-discounts
```

- The dispatch commit SHA is its ID; the body and native Git trailers carry
  the conclusion, evidence, and code references.
- The ledger is append-only. Writers append with exact
  `--force-with-lease` values, so concurrent sessions get optimistic
  concurrency and must acknowledge each other's dispatches
  (`Dispatch-Reviewed`, `Dispatch-Resolves`) rather than silently retry.
- Nothing lands in the working tree; the ledger is fetched only when a
  reviewer or later agent asks for it.

Every operation is two or three lines of plain Git plumbing. The complete
convention — synchronization, appending, commit linkage, verification, and
GitHub constraints — is in [references/protocol.md](references/protocol.md).

## In this repository

- [SKILL.md](SKILL.md) — the always-on agent instruction (115 words,
  961 bytes) that produces the behavior above.
- [references/protocol.md](references/protocol.md) — the Git convention.
- [references/reviewer.md](references/reviewer.md) — independent, antagonistic
  review of a session's code and dispatches.
- [references/evaluation.md](references/evaluation.md) — forward tests.
- [evaluation/README.md](evaluation/README.md) — the optional reproducible
  PR-description research harness.
- [evaluation/RESULTS.md](evaluation/RESULTS.md) — integration findings and
  the completed 10- and 20-case calibrations.

In fresh Go, JavaScript, and Rust trials, the skill triggered without prompt
support, captured pre-seeded and concurrent requirements, linked and published
both histories, and averaged 11/14 under independent antagonistic review.

## PR-description research

The optional harness replays real pull requests with an exact candidate skill,
exports the resulting dispatch ledger before cleanup, and generates paired
pull request descriptions from byte-identical common inputs in two reversed
generation orders. Only the treatment generator sees the validated ledger. A
blinded judge evaluates both A/B orders against the final patch, validation,
and fallible human description; integrity failures are ineligible rather than
scored.

The tracked public corpus contains 20 human-reviewed PRs merged in 2023–2024
across Python, TypeScript, Go, and Rust. It includes point-in-time discussion
captures plus selected review-comment and addressing-commit metadata. The
flywheel proposes new generator/skill pairs from training feedback, selects on
a development split, and evaluates one champion once on a locked test split.
It never overwrites the canonical skill automatically.

The first calibration produced no eligible paired comparison. A
validation-gated 20-case rerun then validated all 20 coding implementations,
but only two strict description comparisons were stable: one development tie
and one locked-test treatment win. The development evidence was below the
promotion minimum, so nothing was promoted or adopted. This remains an
inconclusive effect measurement, not evidence that dispatches generally help
or do not help PR descriptions.
