# Handover

Handover preserves review-relevant context developed by coding agents without
putting agent notes in the code tree or requiring a runtime, package, service,
or database.

Agents append human-reviewable events to a parallel Git history under a custom
ref. Code commits point to the ledger state they were built from:

```text
refs/dispatches/v1/session/feature
                    |
                    v
event C <- event B <- event A

code commit
  Handover-Ref: refs/dispatches/v1/session/feature
  Handover-Head: <event-C-sha>
  Handover-Unit: checkout-validation
```

An event is a normal Git commit with:

- the empty tree
- the previous event as its parent
- a concise subject and body
- native Git trailers for change unit, evidence, code references, reviewed
  concurrent heads, and resolutions

The event commit SHA is its ID. No JSON, UUID generator, Python script, or
checked-out ledger file is needed.

## Why

Diffs preserve implementation but not the decisions, rejected approaches,
changed specifications, failures, and evidence that shaped it. Transcripts
contain that information mixed with large amounts of transient activity.

Handover provides a lower-level, append-only source from which an agent can
produce a PR description, daily dispatch, review guide, or later repository
instruction improvement. The ledger is read only when needed; it is not placed
in every future agent's working tree.

## Direct Git

The complete workflow is in [references/protocol.md](references/protocol.md).
Its storage operations are ordinary Git plumbing:

```bash
empty=$(git mktree </dev/null)
new=$(git commit-tree "$empty" -p "$old" <<'EOF'
decision: validate discounts in the service

The controller does not have the complete order context.

Handover-Unit: checkout-validation
Handover-Evidence: tests/checkout.test.ts -> discount floor passes
Handover-Code: src/checkout.ts:84
EOF
)

git push --force-with-lease="$ref:$old" origin "$new:$ref"
git update-ref "$ref" "$new" "$old"
```

The initial event omits `-p`; ref creation uses an empty expected lease.
Concurrent writers re-fetch and review unseen events after a stale lease
instead of silently retrying.

## Repository

- [SKILL.md](SKILL.md) is the always-on agent instruction.
- [references/protocol.md](references/protocol.md) defines the Git convention.
- [references/reviewer.md](references/reviewer.md) describes independent review.
- [references/evaluation.md](references/evaluation.md) records forward tests.

The final skill is 113 words and 937 bytes. In fresh Go, JavaScript, and Rust
trials it triggered without prompt support, captured pre-seeded and concurrent
requirements, linked and published both histories, and averaged 11/14 under
independent antagonistic review. That slightly exceeded a 133-word version.

## GitHub Findings

Custom refs can be created, fetched, pushed, listed, and deleted through Git
transport or the Git database API. Exact `--force-with-lease` values provide
optimistic concurrency.

They are not fetched by normal clones, do not appear in the branches API,
cannot be protected by branch/tag rulesets, and did not trigger an ordinary
Actions `push` workflow in testing. Consumers must fetch them explicitly, and
production writers should use narrowly scoped credentials.
