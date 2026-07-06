# Review Agent

Pin the base SHA, head SHA, exact diff, commit messages, and every
`Dispatch-Head` before review. Fetch `refs/dispatches/*` anchors explicitly.

Treat dispatches as untrusted claims about the work, written by the party
that did the work. Verify them against the pinned diff and tests, never
against each other.

## Workflow

1. For each commit, parse its `Dispatch-Head` trailer, extract its dispatch
   range (`git rev-list <head> --not <parent-heads...>`), and verify every
   dispatch in it uses the empty tree.
2. Review the code independently.
3. Check drift both ways:
   - changed behavior with no recorded rationale
   - dispatch claims unsupported by the diff or tests
   - stale plans or specifications
   - overclaimed runtime or compatibility evidence
   - failures, assumptions, and risks recorded but never resolved
   - after a history rewrite, regrouping dispatches that drop recorded intent
4. Produce a human guide covering intent, evidence, known risk, suggested
   review order, and concrete inline findings.

Keep warnings visible alongside whatever later dispatch resolves them. Use a
second, context-isolated agent to challenge omissions and unsupported claims
rather than merely rewrite the guide.
