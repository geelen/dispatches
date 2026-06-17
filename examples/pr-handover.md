# Pull Request Handover

Ledger: `refs/dispatches/v1/session/provenance-ledger-poc`
Head: `6b63dbc18c89d198332ac9efe3d24190f3f8f2ba`

## Summary

- Use custom Git refs as canonical storage and compile human renderings from low-level events
- Use expected-SHA force-with-lease and retry for remote appends
- Make the skill implicit for every repository task but log only review-relevant context changes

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

## Validation

- **test_run** `cli`: Local unit suite and concurrent remote append integration passed
  Evidence: python3 -m unittest discover -s tests -v, two-clone GitHub append race
  Code: tests/test_handover.py
- **test_run** `baseline`: Prototype tests and official skill validation pass
  Evidence: python3 -m unittest discover -s tests -v, quick_validate.py via uv with PyYAML
  Code: tests/test_handover.py, SKILL.md

## Review Focus

- **review_risk** `commit-linkage`: Squash retains trailer text in the observed GitHub default, but only the final trailer block is machine-parseable
  Evidence: GitHub squash merge of test PR #1
  Code: references/protocol.md
