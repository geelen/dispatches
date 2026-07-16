# PR-description research harness

This optional harness measures whether a valid Dispatches ledger helps a model
write a better pull request description. It does not add a runtime dependency
to the Dispatches protocol or skill.

The experiment is deliberately paired and generation-order counterbalanced.
For each successful PR Replay trial, the same generator model receives the same
task, final patch, validation, prompt, and optional-input label. The baseline
gets an unavailable value; the treatment gets the validated dispatches.
Each arm runs once first and once second in fresh sessions. Neither generator
sees the historical PR body, accepted patch, supervisor context, reviews, or
replay trace.

The judge sees two anonymous candidates in both A/B orders, plus the final
patch, validation, condition-neutral implementation record, and fallible human
PR description. A result is eligible only when winner, factual-score,
unsupported-claim, and generation-order checks agree and all artifact, replay,
word-budget, and leakage gates pass. Promotion requires a head-to-head win,
per-case factual and validation non-regression, no unsupported treatment
claims, a positive score delta, and zero integrity failures. Human scores are
reported only when the replay patch exactly equals the accepted patch and
remain informational; current promotion checks compare treatment with baseline.
The optimizer sees training feedback only; development selects one champion,
and the locked test split is evaluated once.

## What is implemented

- outer-container inference that mounts only a temporary Codex home, inference
  directory, and native binary—not the host workspace or run artifacts; startup
  auth is removed before the first model request, and remaining temporary
  Codex-home files are scanned for copied credential bytes;
- deterministic candidate-skill installation for a retained PR Replay run;
- a hard preflight for PR Replay's required
  `--worker-instruction-suffix-file` capability, before any model spend;
- exact runner-assigned refs for detached, remote-free workspaces;
- strict linear/empty-tree ledger validation, including merge-parent and
  unsupported subject-prefix rejection;
- export to normalized JSONL plus a self-contained Git bundle before cleanup;
- sealed case manifests with hashes and an explicit input allowlist;
- two-repeat, reversed-order paired generation from one tracked prompt;
- blind, position-swapped structured judging against a human comparator;
- identity-checked replay/generate/judge/propose orchestration;
- train/development selection followed by one untouched champion test;
- fail-closed promotion into a run artifact, never directly into tracked files.

Full replay traces are retained for debugging but are never an evaluation input:
PR Replay traces contain the supervisor's accepted patch and historical review
oracle. The private `lpu-pr-corpus` is supported only through external bundle
paths and must not be copied into this repository.

## Frozen wire contract

Several spellings are baked into completed calibration artifacts, the
recommended rejudging of retained generations, and the PR Replay export
contract, so this harness does not modernize them:

- the treatment condition label and artifact keys (`handover`, `handoverRef`,
  `handoverEvents`, `meanHandoverTotalScore`, and relatives);
- the calibration seed `handover-pr-description-v1`;
- the per-case ref namespace `refs/dispatches/v1/session/`, which the PR
  Replay exporter filters on. Under the current protocol, ref names carry no
  meaning, so this is a wire label, not a version claim.

Renaming any of these orphans every retained artifact; do not touch them
without writing a migration. The ledger validator is also deliberately
stricter than the protocol: a replay session is a single writer, so the
harness rejects merge parents and non-linear chains outright.

## Install and check

The harness is standard-library Python 3.11+. An editable install is optional;
all commands work with `PYTHONPATH`:

```sh
PYTHONPATH=evaluation/src python -m dispatches_eval doctor --pr-replay ../pr-replay
PYTHONPATH=evaluation/src python -m unittest discover -s evaluation/tests -v
```

PR Replay supplies a project-local Bun executable when Bun is not on `PATH`.
Codex inference uses `codex exec --ephemeral --ignore-user-config` inside the
same pinned runtime image used by PR Replay. Only the temporary inference
directory, native Codex binary, and temporary home are mounted. A private auth
copy is consumed during CLI startup, removed at the pre-request marker, and
its token bytes are checked against remaining temporary Codex-home files. Web
search is disabled; the host workspace, replay bundles, traces, references, and
other oracle files are not mounted.

## Pilot one retained replay

The benchmark uses a clean PR Replay integration branch that adds a hashed
worker-instruction suffix and grants instrumented workers write access to the
checkout's Git metadata only. The tracked
`prompts/replay-worker-suffix.md` narrows the meaning of “commit” without
instructing the worker to emit provenance unless the installed skill triggers.
The runner records the exact suffix digest, and the exporter rejects a replay
if that attestation is absent or changed. Code commits, remotes, and pushes
remain forbidden. Do not weaken container isolation or manually insert events
to make a skill trial pass.

`replay` drives PR Replay with a candidate skill, retains the checkout, validates
the exact custom ref, and seals authorized artifacts before anything is deleted:

```sh
PYTHONPATH=evaluation/src python -m dispatches_eval replay \
  --pr-replay ../pr-replay \
  --bundle /path/to/public-bundle \
  --prepared-root ../pr-replay/.prepared \
  --ref refs/dispatches/v1/session/pilot-case-1 \
  --output .evaluation-runs/pilot-case-1
```

The trial is rejected unless the supervisor returns complete, independent
validation passes, the worker produced a conforming ledger, and PR Replay
attests the expected suffix digest. The worker may use `commit-tree` for ledger
objects even though PR Replay correctly forbids code commits and pushes.

To seal a successful retained run produced elsewhere:

```sh
PYTHONPATH=evaluation/src python -m dispatches_eval export \
  --bundle /path/to/bundle \
  --run /path/to/trial \
  --workspace /path/to/trial/workspace \
  --ref refs/dispatches/v1/session/exact-trial \
  --output .evaluation-runs/sealed-case
```

## Generate and judge

```sh
PYTHONPATH=evaluation/src python -m dispatches_eval generate \
  --case .evaluation-runs/sealed-case \
  --output .evaluation-runs/generated

PYTHONPATH=evaluation/src python -m dispatches_eval judge \
  --case .evaluation-runs/sealed-case \
  --generation .evaluation-runs/generated \
  --seed handover-pr-description-v1 \
  --output .evaluation-runs/judgment.json
```

The four generated files (`repeat-1-*` and `repeat-2-*`) differ in information,
not instructions. `generation.json` records both orders, model, runtime image,
Codex version, prompt/schema/output hashes, common-context equality, and every
eligibility gate.

## Run the optimization flywheel

Copy `config/experiment.example.json` into an ignored run area. All configured
paths are resolved relative to the copied file, so rewrite every path-valued
field for its new location as well as adding bundle paths from
`corpus/public-2024.json` and, for the expanded calibration,
`corpus/public-2024-expansion.json` with their train/development/test
assignments. For a
config at `.evaluation-runs/experiment.json` in this repository, for example,
use `../references`, `../SKILL.md`, and `../evaluation/...` for tracked inputs;
a sibling `/workspace/pr-replay` checkout is `../../pr-replay`.
Then run:

```sh
PYTHONPATH=evaluation/src python -m dispatches_eval loop \
  --config .evaluation-runs/experiment.json \
  --output .evaluation-runs/optimization
```

Each candidate iteration reruns the training and development coding tasks with
that iteration's exact skill, exports its ledger, generates both
counterbalanced pairs, and judges both A/B orders. Each non-final iteration
then asks the optimizer for the next complete prompt/skill pair using training
feedback only. All training records, including replay errors and unstable
judgments, may inform the next diagnostic proposal. A cohort below the
configured minimum, including one with no eligible comparison, remains
explicitly non-promotable while the locked test calibration runs once. Identity
hashes reject a changed prompt, skill, schema, model, seed, case, generated
file, reference tree, native Codex distribution, PR Replay tree, or runtime
image at resume boundaries. Effective iteration count is sealed before work,
and training/development execution cannot continue after the locked test has
started. Replay and optimizer outputs are staged atomically. If the parent
process stops after PR Replay has completed and validated, the next invocation
seals that exact identity-bound staging directory instead of rerunning the
coding agent. An incomplete or changed staging identity remains blocked for
operator inspection. To retry a failed replay, an operator must deliberately
remove its retained staging directory, terminal `judgment.json`, and
`judgment.identity.json`; retaining any of them preserves the failure for
diagnosis or blocks a fresh attempt.

The top-level worker and supervisor models are defaults. A case may override
`workerModel`, `supervisorModel`, either effort, `maxTurns`, or `trial`, allowing
the fixed split to measure skill activation across more than one target worker
without changing the paired description comparison.

Among candidates with a complete eligible development cohort and the best
development win/loss result, the shortest pair within the configured mean-score
non-inferiority margin is chosen without reading test results. If no candidate
meets the training minimum, a candidate may be chosen only in diagnostic mode
from the recorded replay failures and judgment feedback; it remains ineligible
for promotion. That champion alone runs on the locked test cases, even if it
missed a stricter development promotion gate; this permits a diagnostic
calibration without tuning on test. A pair is copied to `promoted/` only when
it passes both development and test promotion gates. It is intentionally not
written to the repository's canonical `SKILL.md`; adoption requires inspection
and the normal code-review workflow.

## Corpus and scaling

`corpus/public-2024.json` fixes ten pre-2025 human-reviewed PRs across Python,
TypeScript, Go, and Rust. `corpus/public-2024-expansion.json` adds ten disjoint
cases, including seven locked-test repositories absent from the original
corpus. Every selection records the author, reviewer, selected review-comment
URL, full addressing commit SHA, non-obvious correction, and setup risk.
Repository star counts are discovery metadata only, not immutable inputs or
quality labels.

`corpus/capture-recipes.json` and `corpus/capture-recipes-expansion.json`
contain reconstructed tasks, hidden supervisor contracts, exact accepted
heads, and network-isolated validation recipes for the two fixed cohorts.
Capture and independently revalidate either file with:

```sh
PYTHONPATH=evaluation/src python -m dispatches_eval capture-corpus \
  --recipes evaluation/corpus/capture-recipes.json \
  --pr-replay /path/to/clean/pr-replay \
  --output .evaluation-runs/public-corpus
PYTHONPATH=evaluation/src python -m dispatches_eval revalidate-corpus \
  --capture .evaluation-runs/public-corpus/capture.json \
  --pr-replay /path/to/clean/pr-replay \
  --prepared-root .evaluation-runs/public-prepared \
  --output .evaluation-runs/public-revalidations
```

Do not reuse the PR description as the starting task: that would leak the human
comparator into both generators. Capture bot-free review evidence, pin the exact
accepted state, and validate the historical patch before spending model runs.
Discussion capture is point-in-time evidence: edited or deleted GitHub comments
may be unavailable, so it is not an immutable or complete review history.

Twenty cases are still calibration, not statistical proof. The current strict
stability gates left only two eligible comparisons. Scaling should first add a
second independent judge family and targeted repeat analysis, then expand to
hundreds or thousands with human calibration on disagreements, confidence
intervals, and repository-family stratification.
