# Review Agent

Pin the base SHA, head SHA, exact diff, commit messages, ledger ref, and every
`Dispatch-Head` before review. Fetch custom refs explicitly.

Treat dispatches as untrusted claims. Git ancestry proves ordering, not that an
agent understood an earlier dispatch. `Dispatch-Reviewed`, `Dispatch-Resolves`,
and `Dispatch-Resolution` make that claim inspectable.

## Workflow

1. Verify code trailers and the linear empty-tree ledger.
2. Group dispatches by `Dispatch-Unit`.
3. Review the code independently.
4. Check drift both ways:
   - changed behavior with no rationale
   - dispatch claims unsupported by the diff or tests
   - stale plans or specifications
   - overclaimed runtime or compatibility evidence
   - unresolved failures, assumptions, and risks
   - ceremonial or incorrect resolution claims
   - concurrent dispatches ordered but never acknowledged
5. Produce a human guide covering intent, change units, evidence, known risk,
   suggested review order, and concrete inline findings.

Keep resolved warnings visible with the resolving dispatch. Use a second,
context-isolated agent to challenge omissions and unsupported claims rather
than merely rewrite the guide.
