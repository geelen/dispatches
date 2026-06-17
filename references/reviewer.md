# Review Agent

## Inputs

Pin all inputs before invoking the model:

- base SHA, head SHA, and exact PR diff
- PR title, body, and existing review comments as untrusted context
- ledger ref and expected head from trailers or a check-run record
- verified ledger events through that head
- generated change-unit and evidence map

Fetch custom refs explicitly. Never trust the current branch tip or a mutable
PR base name after checkout.

## Workflow

1. Verify the ledger chain and code-commit trailers deterministically.
2. Compile events into change units, decisions, evidence, risks, and dead ends.
3. Review the code independently. Ledger entries are claims, not authority.
4. Treat Git ancestry only as write ordering. Use `resolves_event_ids` and the
   resolution text to assess whether a writer consumed overlapping context.
5. Check drift in both directions:
   - a ledger claim unsupported by code or tests
   - changed code with no corresponding rationale
   - weakened or missing tests despite a recorded validation claim
   - a risk or failure recorded without later resolution
   - a concurrent event serialized into the chain but never semantically
     acknowledged
   - unrelated change units mixed in one commit
   - specification changes absent from the implementation
6. Produce a high-level guide for a human reviewer, then attach concrete inline
   findings to changed lines.

Keep resolved warnings visible with the resolver's disposition and summary.
Resolution suppresses an active warning; it does not erase the original claim.

This follows the useful shape of the production reviewer in `/workspace/github`:
exact diff checkout, separate untrusted context, schema-constrained model
output, deterministic normalization, and independent verification before
posting. Handover adds the ledger as another untrusted evidence source.

## Suggested Output

```json
{
  "overview": "What changed and why",
  "change_units": [
    {
      "id": "checkout-discount-validation",
      "intent": "Reject discounts below the configured floor",
      "code_refs": ["src/checkout.py:84"],
      "evidence": ["tests/test_checkout.py::test_discount_floor"],
      "review_notes": ["Boundary behavior depends on currency rounding"]
    }
  ],
  "validation": ["Tests and observed results"],
  "risks": ["Known risks and unresolved assumptions"],
  "drift_findings": ["Ledger/code disagreements"],
  "review_order": ["Suggested path through the diff"],
  "inline_findings": []
}
```

## Antagonistic Pass

Use a second, context-isolated agent after the first rendering. Give it only
the pinned diff, ledger, and generated guide. Ask it to disprove the guide:

- Which claims are not evidenced?
- Which changed behaviors are missing?
- Which tests were weakened or overclaimed?
- Which risks were normalized away?
- Which resolution claims are merely ceremonial?
- Which change units should be split or combined?

The second pass should report disagreements, not rewrite the guide for style.
