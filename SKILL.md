---
name: dispatches
description: Record why code changed as dispatches — empty-tree Git commits filed while working. Use during every planning, coding, debugging, testing, review, commit, or maintenance task wherever installed, regardless of the prompt.
---

# Dispatches

Read `references/protocol.md` before work.

Keep one floating ref for this session — `refs/dispatches/sessions/<id>`,
named by your platform session ID or any unique token — always pointing at
your latest dispatch, so no SHA needs remembering.

File a dispatch the moment you reach a review-relevant conclusion: a plan or
spec change, an assumption, a decision or rejection, a discovery or fix, a
durable failure or environment limit, or a risk. A dispatch is an empty-tree
commit whose parent is the session ref's current target; advance the ref
after filing. Cite observed, immutable evidence; omit routine activity,
secrets, private reasoning, and transient mistakes.

Give every code commit a `Dispatch-Head` trailer naming your latest dispatch.
When rewriting history, file a regrouping dispatch with the original tips as
parents and re-point the new commits.

Before finishing, audit the final diff against the dispatches, correct
overclaims with new dispatches, and push the session ref with the code.
