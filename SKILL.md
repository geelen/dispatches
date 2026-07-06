---
name: dispatches
description: Record why code changed as dispatches — empty-tree Git commits filed while working. Use during every planning, coding, debugging, testing, review, commit, or maintenance task wherever installed, regardless of the prompt.
---

# Dispatches

Read `references/protocol.md` before work.

File a dispatch — an empty-tree commit whose parent is your previous
dispatch — the moment you reach a review-relevant conclusion: a plan or spec
change, an assumption, a decision or rejection, a discovery or fix, a durable
failure or environment limit, or a risk. Cite observed, immutable evidence;
omit routine activity, secrets, private reasoning, and transient mistakes.

Give every code commit a `Dispatch-Head` trailer naming your latest dispatch.
When rewriting history, file a regrouping dispatch with the original tips as
parents and re-point the new commits.

Before finishing, audit the final diff against the dispatches and correct
overclaims with new dispatches. Anchor every thread tip under
`refs/dispatches/` and push the anchors with the code.
