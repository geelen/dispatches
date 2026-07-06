# Evaluation results

These are engineering results and two public calibrations completed from
2026-07-01 through 2026-07-03. The current 20-case run produced only two
eligible paired comparisons, which is still too little evidence to estimate
whether Dispatches improves pull request descriptions. Ignored raw artifacts
remain under `.evaluation-runs/` on the machine that produced them.

## Current 20-case result

The validation-gated rerun used all ten original cases plus ten previously
unseen pre-2025 pull requests. Its fixed split was eight training, five
development, and seven locked-test cases; the seven test repositories do not
occur in the original cohort or the development expansion. The exact
configuration snapshot has SHA-256
`07a00e955ec26850d049501aa65b682694d41aa19637c32e9ed2031302469f16`.

All 20 coding-agent implementations reached PR Replay's `complete` state and
passed their independent validation recipes. This is the clearest operational
improvement over the earlier replay, where only 5/10 implementations validated.
It means the description experiment received usable implementations; it does
not by itself say that Dispatches improved their descriptions.

Eighteen cases passed the harness integrity boundary. Two valid implementations
were excluded before scoring: Shuttle used a ledger subject outside the
protocol allowlist, and Pixi #1069 had a retained-diff mismatch because its
validation recipe wrote diagnostic files into the checkout. The latter recipe
now writes those files under `/tmp`, with a regression test, without rewriting
the preserved run result.

Only two description comparisons were stable across generation repeats and
both blind A/B orders. Lip Gloss #253 was a tie on development. Clap #5181 was
a Dispatches win on locked test, with a +1.5 total-score delta and zero
factual-support delta. The other 18 cases were ineligible: two failed integrity
and 16 changed winner or correctness signals across repeats or order swaps. The
locked-test summary's 12 unsupported-treatment-claim count is the sum of claim
entries across the four judgments of the single eligible Clap comparison. It
does not mean 12 distinct claims or describe the six ineligible test cases.

The Clap win also needs a qualitative caveat. Both descriptions scored only
2–3/4 on factual support and contained unsupported claims about accepted number
syntax or measured size. Dispatches won because it exposed the scanner's exact
grammar boundaries and the central reviewer risk more clearly than baseline,
not because it produced a fully reliable description.

The recorded status is `champion-rejected-on-development`. No candidate was
promoted or copied into the canonical skill or prompt. That conclusion is
appropriate: development had only one eligible tie against a configured
minimum of three, and test had only one eligible result against a minimum of
five. This is insufficient development evidence, not a loss on merit. The
stable Clap result is a useful case study, not an adoption result. The locked
split is now consumed; any optimization informed by these outcomes needs a new
locked split for an unbiased final evaluation.

Two directional near-misses illustrate why the eligible count is so low. Both
generation repeats preferred Dispatches for Go Task and baseline for tRPC, but
each failed the cross-repeat unsupported-claim-presence gate. A winner-only
reading would therefore be 1–1 on those two cases, while the configured strict
reading scores neither. The smallest useful follow-up is to rejudge the
retained generations with more repeats and a second judge family before paying
to replay more coding tasks.

## Deterministic checks

- Forty-three unit/integration tests pass for sealed artifact boundaries,
  strict linear/empty-tree ledger validation, self-contained Git bundle export,
  paired common-context equality, blind order mapping, per-case non-regression,
  diagnostic continuation without promotion below cohort minima, duplicate-ID
  rejection, locked-test finality, retained-artifact identity, candidate-skill
  validation, profile-injection boundaries, validation-recipe side effects,
  and identity-bound recovery of a completed replay staging directory.
- Ruff reports no issues.
- `doctor` finds Git, Codex CLI 0.142.5, existing Codex authentication, the PR
  Replay CLI, Docker, and the pinned inference runtime image.
- Direct structured-output calls through existing Codex auth succeeded in the
  outer runtime container with `gpt-5.4-mini`. A shell canary confirmed that
  `/workspace/dispatches/SKILL.md` was absent and `/codex-home/auth.json` was
  unreadable after startup; the harness found no copied credential bytes in
  remaining temporary Codex-home files. This exercises the intended
  filesystem-oracle and credential boundaries.

## Upstream inputs

The private `lpu-pr-corpus` work exercised multi-turn supervision, independent
validation, and recovery from hidden review concerns. Those bundles remain
private, are mostly post-2024, and contain supervisor-oracle traces. They were
neither copied into this repository nor treated as the public benchmark.

Separate PR Replay work captured and exercised two publishable 2026 GitHub
examples. Strong and small workers both reproduced plausible but incorrect
pre-feedback designs, which helped establish the required replay interface.
Those examples likewise do not replace the pre-2025 Dispatches cohort.

## Skill activation and replay integration

Three early dependency-free replays showed that all candidate skill wordings
triggered and were read, but PR Replay's higher-priority “Do not commit” rule
also suppressed `commit-tree` ledger objects. The harness correctly rejected
all three despite successful code and validation and retained the shortest
116-word / 960-byte candidate rather than attributing the interface failure to
skill quality.

A clean local PR Replay integration branch provides the narrow interface the
experiment needs:

- `f65d29a` gates successful replay completion on independent validation;
- `057dae7` adds a non-empty, bounded, NUL-free
  `--worker-instruction-suffix-file`, appends it at developer priority, and
  records the exact raw-file SHA-256 in both metrics and the start trace;
- `76dc334` grants instrumented workers write access to the checkout's `.git`
  metadata while leaving code-commit, remote, and push prohibitions intact;
- `2bdcf1b` and `3f923f5` restore ownership around patch revalidation and diff
  capture; and
- `7ebb7d6` reopens the retained workspace after diff capture so the harness
  can verify and export the ledger.

The synthetic replay at `.evaluation-runs/e2e-run-v5` completed with independent
validation and a worker-authored two-event ledger under the runner-assigned ref.
The exporter verified the suffix attestation, exact linear empty-tree history,
event contents, and self-contained Git bundle before sealing the case. The
harness did not insert an event.

## Description and judge pipeline

The synthetic replay passed through the complete paired pipeline twice in
reversed generation order. All four descriptions passed common-context,
leakage, validation, and word-budget gates. The judge receives the same
condition-neutral validated implementation record in both candidate orders, so
it can check a provenance-derived claim without learning which generator saw
the record.

The final low-effort smoke was deliberately fail-closed: its swapped A/B passes
and generation repeats were not fully stable, so the case was ineligible even
though one repeat preferred the treatment. This validated the inconsistency
gates but was not an effect estimate. The public run used `gpt-5.6-sol` at
extra-high effort for judging.

## Original public corpus

`corpus/public-2024.json` fixes ten human-reviewed PRs merged in 2023–2024 across
Python, TypeScript, Go, and Rust. `corpus/capture-recipes.json` supplies a
reconstructed task, hidden supervisor contract, exact final PR head, evidence
cutoff, and validation recipe for each. The split is four train, two
development, and four locked-test cases; test repositories do not appear in
train or development.

The final capture is `.evaluation-runs/public-corpus-v10`. Its tracked recipe
SHA-256 is
`e19bb1df1dd221e953281ffd398fe99ce880c84e33b1b419185a8d68658921e2`,
and its capture-manifest SHA-256 is
`07ead48e307b2d778c49416292e96e78f1a163e0987e28a05f15ebb52dda451e`.
All ten accepted patches passed their network-isolated validation recipes.

`corpus/public-2024-expansion.json` and
`corpus/capture-recipes-expansion.json` add ten disjoint cases: three
development cases and seven locked-test cases from fresh repositories. All ten
accepted patches in the expansion also passed their independent recipes. Six
recipes across the combined cohort were broadened after an audit found
patch-specific or zero-test false positives; the accepted patches passed the
hardened commands before the 20-case model run.

Setup ran before measurement and cached dependencies inside the workspace.
Rust cases used their historical 1.73/1.76 toolchains, Node package managers
were pinned, Cypress's unrelated binary download was disabled, and temporary
Git repositories received a neutral identity. GitHub PR bodies and discussions
remain mutable, fallible, point-in-time comparators rather than gold answers or
promotion gates.

## Earlier ten-case auto-research run

The exact configuration snapshot has SHA-256
`6989d3f8db780fb2492df8eea9ea07f11adb452e49ed39620ad471cc4a8d7543`.
Cases alternated `gpt-5.4-mini` and `gpt-5.6-luna` workers at high effort;
supervision used `gpt-5.6-sol` at extra-high effort. Description generation used
`gpt-5.4-mini` at high effort, while judging and optimization used
`gpt-5.6-sol` at extra-high effort.

| Iteration | Skill / prompt size | Eligible train + development | Integrity failures | Result |
| --- | ---: | ---: | ---: | --- |
| 0 | 116 / 184 words | 0 / 6 | 3 | Initial tracked pair |
| 1 | 138 / 217 words | 0 / 6 | 2 | Diagnostic proposal only |

In iteration 0, Changesets and both Pixi replays failed independent validation.
The remaining three replays were valid, but their repeated, position-swapped
judge results were unstable. In iteration 1, Changesets validated, while both
Pixi replays still failed; all four valid comparisons remained judge-unstable.
Consequently neither iteration produced a comparative score or winner, and no
replay patch exactly matched its accepted-patch comparator.

The optimizer's only proposal added explicit instructions to distinguish an
observed successful command from demonstrated test or package coverage. The
zero-eligible training cohort does not establish that this change helped. With
no eligible development candidate, the selector entered
`diagnostic-ineligible-development` mode and chose the shorter original
116-word skill and 184-word prompt for the single locked test. That selection
was a deterministic diagnostic choice, not development approval.

## Earlier locked test and interpretation

The locked test produced 0/4 eligible comparisons and two integrity failures.
SQLFluff and urql produced independently valid implementations, but their
judgments were unstable. Shuttle failed independent validation with four Rust
compile errors. Go Task failed because its output did not satisfy the configured
contract. There are therefore no locked-test comparative scores to interpret.

The recorded status is `champion-rejected-on-development`; nothing was copied
to a promoted artifact or adopted into the canonical skill or prompt. The run
demonstrates that the harness rejects invalid implementations and unstable
judgments, but it cannot support a positive, negative, or tie conclusion about
the value of Dispatches provenance. Because the locked split has now been
consumed, any future optimization informed by these outcomes needs a newly
locked final-test split for an unbiased final evaluation.

## Post-run hardening

A final audit after the preserved run sealed the effective iteration count,
prevented any further training or development execution after the locked test
begins, bound corpus revalidation and every resumable optimizer/judge/error
artifact to exact inputs, and added native Codex plus reference-tree identity.
It also made factual-score and unsupported-claim stability apply across both
generation repeats and rejects ledger subjects outside the protocol allowlist.

These stricter checks do not rewrite the raw result hashes above. The audit
found one `validation:` subject in the iteration-1 Tilt ledger that the final
validator would reject; that case was already judgment-ineligible, so the
inconclusive and non-promotion conclusions are unchanged. Because the completed
run predates the new identity sidecars, treat it as preserved evidence rather
than a resumable final-harness run; use a fresh output directory for another
experiment.
