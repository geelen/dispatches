---
name: handover-ledger
description: Maintain the repository's append-only, human-reviewable provenance ledger during every planning, coding, debugging, testing, review, commit, and maintenance task. Use for all work in any repository with this skill installed, regardless of the user's prompt, so decisions and evidence are not lost.
---

# Handover Ledger

Locate this skill's `scripts/handover.py` and run it from the repository root.

At the start, check `status`; initialize the inferred ledger if absent. Use
`--remote origin` when authenticated remote storage is appropriate, otherwise
keep the ref local and record the environment limitation.

Append a compact event after:

- accepting a plan or specification change
- choosing or rejecting an approach, or relying on an assumption
- discovering a constraint or non-obvious cause
- a meaningful test failure, test result, or environment problem
- implementing a non-obvious fix or identifying review risk

Record the conclusion, not private chain-of-thought. Include evidence and code
refs when available. Never record secrets, routine commands, or polished
running commentary.

```bash
python3 <skill-dir>/scripts/handover.py append \
  --type decision \
  --change-unit <unit> \
  --summary "<compact conclusion>" \
  --evidence "<command, test, issue, or URL>" \
  --code-ref "<path:line>" \
  [--remote origin]
```

Append before context is likely to be lost. After each code commit, run
`attach --unit <unit>` to add `Handover-Ref`, `Handover-Head`, and
`Handover-Unit` trailers. Before handoff, append final validation or unresolved
risk, then run `verify`.

The CLI retries concurrent remote appends. Do not force-update, delete, or
replace a ledger ref.
