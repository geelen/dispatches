# Dispatches

You receive a pull request. The diff shows what changed, **and a well-written
description should tell you why**. But when the author is a coding agent, the
description gets written at the end — after hours of work in which the
context that shaped each change has been compacted away.

What you need is exactly the things that go missing: what was surprising, what was
tried and abandoned, which requirements only emerged mid-task. Dispatches
gives your agent a way to **capture those the moment they happen** and records them alongside (but not inside) the commits they produce.

## How it works

You prompt an agent:

```text
──────────────────────────────────────────────────────────────────────────
 > Add discount codes to checkout. Order totals must never go negative.
──────────────────────────────────────────────────────────────────────────
```

Partway through, it hits something the prompt never anticipated — the kind of
thing a human author would flag for a reviewer. It files a dispatch: an
ordinary Git commit that carries no files, whose message is the finding.

```text
$ git cat-file -p 41d2aa7
tree 4b825dc642cb6eb9a060e54bf8d69288fbee4904
parent 8c90211de5b1f0c2ae7be...
author agent <agent@example.com> 1751784000 +1000
committer agent <agent@example.com> 1751784000 +1000

discovery: stacked discount codes drive totals negative

Two 60% codes applied in sequence take the subtotal below zero before
shipping is added — "never negative" needs a floor inside priceOrder,
not the UI, or every other client stays exposed. Regression test added.
```

The `tree` is the well-known empty tree — every dispatch carries no files.
The `parent` is the dispatch before it, so a session's dispatches form a
thread. When the work lands, the code commit names the dispatch it was built
under:

```diff
$ git show 9f31c2e
commit 9f31c2e4c1a86e02d97f4...
Author: agent <agent@example.com>

    Add discount codes to checkout

    Dispatch-Head: 41d2aa79cf03bd118a2c6...

diff --git a/src/checkout.ts b/src/checkout.ts
@@ export function priceOrder(order: Order): Quote {
-  const total = subtotal - discount + shipping;
+  const total = Math.max(subtotal - discount, 0) + shipping;

diff --git a/tests/checkout.test.ts b/tests/checkout.test.ts
@@
+test("stacked 60% codes clamp the total at zero", () => {
+  const quote = priceOrder(orderWith(["SAVE60", "SAVE60"]));
+  expect(quote.total).toBe(SHIPPING_FLAT);
+});
```

One trailer, one SHA. The reviewer gets the diff and the reasoning that
produced it, cross-referenced and independently checkable.

## How it's generated

The capture is done by the agent itself, under a small always-on skill —
currently ~292 tokens ([SKILL.md](SKILL.md)). It instructs the agent to file
a dispatch whenever it
reaches a conclusion a reviewer would care about — a decision between
approaches, a rejected path, a discovery, a failure, a risk — at the moment
it happens, citing evidence it has actually observed. Nothing is generated
after the fact: once a session ends and its context is gone, intent can't be
recovered, only invented.

Whether an instruction that small can reliably produce a record worth
reviewing is the open question of this project, and PRs that sharpen or
challenge it are welcome.

## What it's for

Dispatches is not a channel for agents to share context — there is already
plenty of tooling for feeding one session into the next. It preserves what
would otherwise be lost, so that specialized agents arriving later can
discover it. Pull request review is the obvious consumer. A subtler one is
the merge conflict: the other branch spent all day deleting every instance of
the thing you just added three more of. Their dispatches tell you what they
were thinking — even when the collision is semantic and Git reports no
conflict at all.

## How it's stored

Dispatches are addressed by SHA everywhere. They point at each other through
normal parent links, and code commits point into the graph with a single
trailer:

```text
dispatches:   d1 <- d2 <- d3 <- d4     empty-tree commits
                    ^           ^
                    |           |
code:               c1 <------- c2     Dispatch-Head trailers
```

- The dispatches that explain a commit are the ones reachable from its
  `Dispatch-Head` but not from its parent's: the story of `c2` is
  `git rev-list d4 --not d2`, which yields `d3` and `d4`. Tooling stops
  traversing where the parent commit's head begins.
- There is no shared log and nothing to contend for. Separate sessions write
  separate threads; like all Git history, the graph is append-only because
  every node is content-addressed.
- Because it is a graph, history rewrites are first-class: squash a day's
  work into three logical commits, give each a fresh dispatch explaining the
  grouping with the original thread as its parent, and the original intent
  stays reachable — and auditable — behind the rewrite.
- Refs appear only as cursors. Git reachability follows parent links, not
  trailer text, so each session keeps one floating ref —
  `refs/dispatches/sessions/<session-id>` — pointing at its latest dispatch.
  That single ref keeps the thread alive across `git gc`, makes it pushable,
  supplies the parent of the next dispatch so the agent never has to hold a
  SHA in its context, and leaves a findable tip even when a session's
  investigation never produced a commit. Where a platform makes sessions
  shareable, the session ID links the thread back to the full transcript.
  Never `refs/heads/` or `refs/tags/` — too much existing tooling assumes
  those hold code.

The complete convention — session refs, filing, linking, rewriting,
verifying — is in [references/protocol.md](references/protocol.md).

## Similar projects

- [Git notes](https://git-scm.com/docs/git-notes) attaches metadata to existing
  objects through separate mutable refs, whereas Dispatches gives each finding
  its own immutable identity and causal parentage.
- [git-meta](https://git-meta.com/) is a convergent mutable metadata database
  under `refs/meta/*`, whereas Dispatches is an append-only causal graph whose
  record identities survive code-history rewrites.
- [Mainline](https://mainline.sh/) records and merges task-level agent intent
  through a dedicated CLI and Git notes, whereas Dispatches is a minimal
  convention for granular findings cited directly by code commits.
- [Entire](https://github.com/entireio/cli) captures complete agent sessions and
  code snapshots for restoration and replay, whereas Dispatches records only
  durable conclusions that later reviewers or agents should discover.
- [git-memento](https://github.com/mandel-macaque/memento) stores cleaned agent
  transcripts as Git notes attached to code commits, whereas Dispatches stores
  selected findings as independent objects that can exist without a code commit.
- [ndrstnd](https://github.com/truizlop/ndrstnd) reconstructs an evidence-linked
  review narrative from the finished diff at review time, whereas Dispatches
  records findings first-person at the moment they happen.
- [Radicle Collaborative Objects](https://radicle.xyz/guides/protocol) provide
  general signed social artifacts within Radicle's peer-to-peer collaboration
  protocol, whereas Dispatches narrowly preserves agent findings in ordinary
  Git repositories.

## In this repository

- [SKILL.md](SKILL.md) — the always-on agent instruction.
- [references/protocol.md](references/protocol.md) — the Git convention.
- [references/reviewer.md](references/reviewer.md) — how an independent
  reviewer consumes dispatches.
- [references/evaluation.md](references/evaluation.md) — forward tests of an
  earlier revision of the protocol.
- [evaluation/README.md](evaluation/README.md) — an optional, reproducible
  harness that measures whether dispatches improve PR descriptions.
- [evaluation/RESULTS.md](evaluation/RESULTS.md) — calibration write-ups; the
  effect measurement is so far inconclusive.
