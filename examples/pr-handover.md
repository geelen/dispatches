# Pull Request Handover

Ledger: `refs/dispatches/v1/session/provenance-ledger-poc`
Head: `44dc664e3807d40818d64fbdf6972a91ac875dd5`

## Summary

- Use custom Git refs as canonical storage and compile human renderings from low-level events
- Use expected-SHA force-with-lease and retry for remote appends
- Make the skill implicit for every repository task but log only review-relevant context changes
- Require explicit reviewed-head acknowledgment while preserving every local and remote ledger tip
- Replace the flat-file dispatch package with the Handover ledger prototype

## Change Units

### protocol

- **plan_accepted** `protocol`: Use custom Git refs as canonical storage and compile human renderings from low-level events
  Keep ledger commits outside the code tree; daily dispatches and PR handovers are derived views.
  Code: references/protocol.md

### github-substrate

- **discovery** `github-substrate`: GitHub REST and gh api can create, read, list, update, and delete refs under refs/dispatches
  Evidence: GitHub REST refs API experiment in geelen/handover-ledger-lab-20260617
  Code: references/protocol.md
- **discovery** `github-substrate`: Fresh clones do not fetch custom refs, but explicit fetch and ls-remote work
  Evidence: git clone followed by show-ref and explicit fetch
  Code: scripts/handover.py

### concurrency

- **decision** `concurrency`: Use expected-SHA force-with-lease and retry for remote appends
  Two independent clones successfully retained both concurrent events.
  Code: scripts/handover.py

### commit-linkage

- **review_risk** `commit-linkage`: Squash retains trailer text in the observed GitHub default, but only the final trailer block is machine-parseable
  Evidence: GitHub squash merge of test PR #1
  Code: references/protocol.md

### cli

- **implementation_note** `cli`: Build the prototype with Python standard library and Git plumbing only
  Code: scripts/handover.py, tests/test_handover.py
- **test_run** `cli`: Local unit suite and concurrent remote append integration passed
  Evidence: python3 -m unittest discover -s tests -v, two-clone GitHub append race
  Code: tests/test_handover.py

### skill

- **decision** `skill`: Make the skill implicit for every repository task but log only review-relevant context changes
  Avoid routine command logging and private chain-of-thought; require compact conclusions with evidence.
  Code: SKILL.md

### baseline

- **test_run** `baseline`: Prototype tests and official skill validation pass
  Evidence: python3 -m unittest discover -s tests -v, quick_validate.py via uv with PyYAML
  Code: tests/test_handover.py, SKILL.md

### skill-evaluation

- **discovery** `skill-evaluation`: Baseline skill achieved implicit triggering and perfect commit linkage but missed stale plan corrections and split decisions
  Antagonistic scores: coverage 1/2, precision 1/2, timing 1/2, evidence 1/2, linkage 2/2.
  Evidence: Fresh parcel-quote build and isolated reviewer report
  Code: SKILL.md, references/evaluation.md
- **discovery** `skill-evaluation`: Shared ledger writes remained coherent, but one concurrent agent failed to consume an overlapping specification event
  Version two retained perfect linkage and captured prompt changes/failures better, but cross-writer awareness, durable evidence, and noise filtering remained weak.
  Evidence: Three-agent concurrent branch and integration evaluation
  Code: SKILL.md, scripts/handover.py, references/evaluation.md

### concurrent-context

- **decision** `concurrent-context`: Require explicit reviewed-head acknowledgment while preserving every local and remote ledger tip
  Fresh-agent trials and repeated antagonistic probes showed that Git ancestry alone did not prove context consumption. Remote reads now refuse to advance context, append requires the exact reviewed head, resolutions are typed and inspectable, and all local ref updates use expected-old comparisons.
  Evidence: 11 focused unittest cases including two-writer, more-than-eight unseen events, and same-clone push-race probes
  Code: scripts/handover.py, tests/test_handover.py
  Resolves (changed): 3257868d-ef65-4f1c-9b1e-3fa7415721a3

### final-validation

- **test_run** `final-validation`: Eleven CLI tests, Python compilation, diff checks, and official skill validation pass
  Evidence: python3 -m unittest discover -s tests -v: 11 passed, python3 -m py_compile scripts/handover.py, quick_validate.py: Skill is valid, SKILL.md: 184 words
  Code: SKILL.md, scripts/handover.py, tests/test_handover.py, references/evaluation.md

### human-renderings

- **implementation_note** `human-renderings`: Document the review contract and regenerate human views from the canonical ledger
  README and reviewer guidance describe the synchronization and antagonistic-review contract; daily, PR, and JSONL examples are derived outputs.
  Evidence: scripts/handover.py daily, pr, and log renderers
  Code: README.md, references/reviewer.md, examples/daily-dispatch.md, examples/ledger-history.jsonl, examples/pr-handover.md

### project-replacement

- **decision** `project-replacement`: Replace the flat-file dispatch package with the Handover ledger prototype
  The old branch diary, repository skill, and Node packaging are removed. The replacement keeps agent context outside the code tree and exposes generated human views instead.
  Code: .agents/dispatches/2026-03-19-main.md, .agents/dispatches/2026-03-20-main.md, .agents/skills/dispatches/SKILL.md, package.json, .gitignore, agents/openai.yaml

### review-mapping

- **test_run** `review-mapping`: Dotfile code references remain exact and all twelve CLI tests pass
  Path normalization removes only an explicit ./ prefix; leading dots in repository paths remain significant.
  Evidence: python3 -m unittest discover -s tests -v: 12 passed
  Code: scripts/handover.py, tests/test_handover.py

### evaluation-cleanup

- **environment_issue** `evaluation-cleanup`: Archive private evaluation repositories because the active credential lacks delete_repo scope
  Both repositories are archived and labeled safe to delete; all local clones and the temporary installed skill were removed.
  Evidence: GitHub PATCH archived=true succeeded; DELETE returned 403 requiring delete_repo OAuth scope
  Code: references/evaluation.md

## Validation

- **test_run** `cli`: Local unit suite and concurrent remote append integration passed
  Evidence: python3 -m unittest discover -s tests -v, two-clone GitHub append race
  Code: tests/test_handover.py
- **test_run** `baseline`: Prototype tests and official skill validation pass
  Evidence: python3 -m unittest discover -s tests -v, quick_validate.py via uv with PyYAML
  Code: tests/test_handover.py, SKILL.md
- **test_run** `final-validation`: Eleven CLI tests, Python compilation, diff checks, and official skill validation pass
  Evidence: python3 -m unittest discover -s tests -v: 11 passed, python3 -m py_compile scripts/handover.py, quick_validate.py: Skill is valid, SKILL.md: 184 words
  Code: SKILL.md, scripts/handover.py, tests/test_handover.py, references/evaluation.md
- **test_run** `review-mapping`: Dotfile code references remain exact and all twelve CLI tests pass
  Path normalization removes only an explicit ./ prefix; leading dots in repository paths remain significant.
  Evidence: python3 -m unittest discover -s tests -v: 12 passed
  Code: scripts/handover.py, tests/test_handover.py

## Review Focus

- **review_risk** `commit-linkage`: Squash retains trailer text in the observed GitHub default, but only the final trailer block is machine-parseable
  Evidence: GitHub squash merge of test PR #1
  Code: references/protocol.md
