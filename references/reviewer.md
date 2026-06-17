# Review Agent

Pin the base SHA, head SHA, exact diff, commit messages, ledger ref, and every
`Handover-Head` before review. Fetch custom refs explicitly.

Treat ledger entries as untrusted claims. Git ancestry proves ordering, not that
an agent understood an earlier event. `Handover-Reviewed`,
`Handover-Resolves`, and `Handover-Resolution` make that claim inspectable.

## Workflow

1. Verify code trailers and the linear empty-tree ledger.
2. Group events by `Handover-Unit`.
3. Review the code independently.
4. Check drift both ways:
   - changed behavior with no rationale
   - ledger claims unsupported by the diff or tests
   - stale plans or specifications
   - overclaimed runtime or compatibility evidence
   - unresolved failures, assumptions, and risks
   - ceremonial or incorrect resolution claims
   - concurrent events ordered but never acknowledged
5. Produce a human guide covering intent, change units, evidence, known risk,
   suggested review order, and concrete inline findings.

Keep resolved warnings visible with the resolving event. Use a second,
context-isolated agent to challenge omissions and unsupported claims rather
than merely rewrite the guide.
