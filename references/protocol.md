# Handover Protocol 0.1

## Scope

The protocol captures structured, review-relevant provenance:

- decisions and accepted plans
- assumptions and rejected approaches
- discoveries and specification changes
- meaningful failed commands, test failures, and environment problems
- test evidence and reviewer warnings

It does not capture private chain-of-thought, secrets, routine shell history,
or a transcript summary.

## Layers

1. **Ledger events** are immutable, low-level facts or claims appended by
   working agents.
2. **Change units and evidence maps** are normalized views compiled across
   events, commits, and code references.
3. **Human renderings** include daily dispatches, PR handovers, review guides,
   diagrams, and storyboards.

Only the first layer is canonical. Higher layers can be regenerated for a
particular audience.

## Object Layout

Recommended refs:

```text
refs/dispatches/v1/session/<session-id>
refs/dispatches/v1/pr/<pull-request-number>
```

Each ref points to a commit. Each commit tree contains exactly one
`event.json`; its sole parent is the previous ledger commit. The initial
ledger commit has no parent. This prevents the ledger walk from entering the
code history and makes one append equal one commit.

```mermaid
flowchart LR
  R["refs/dispatches/v1/pr/123"] --> E3["event C commit"]
  E3 --> E2["event B commit"]
  E2 --> E1["event A commit"]
  C["code commit"] -. "trailers" .-> R
  C -. "Handover-Head" .-> E3
```

## Event Schema

```json
{
  "schema_version": "0.1",
  "event_id": "8df47c7f-6c47-4516-a75f-e5743199ee47",
  "parent_event_ids": ["a-prior-event-id"],
  "session_id": "codex-thread-or-session",
  "agent_id": "codex",
  "timestamp": "2026-06-17T09:05:00Z",
  "type": "decision",
  "change_unit": "checkout-discount-validation",
  "summary": "Validate discounts in the service layer",
  "details": "The controller lacks the complete order context.",
  "evidence": ["tests/test_checkout.py::test_discount_floor"],
  "code_refs": ["src/checkout.py:84"],
  "resolves_event_ids": [],
  "resolution": "",
  "reviewed_remote_head": "",
  "visibility": "human-reviewable"
}
```

Event IDs remain stable across append retries. `parent_event_ids` and the Git
commit parent encode storage ancestry. They do not prove that the writer read
or understood concurrent events. `resolves_event_ids` records an explicit
semantic acknowledgment of prior events that overlap the current work.
`resolution` is `changed`, `confirmed`, or `no-effect`.
`reviewed_remote_head` records the exact concurrent head explicitly reviewed
before an append. These three fields are optional when reading early 0.1
events, but every newly written event includes them.

## Append Protocol

For a remote append:

1. Resolve and explicitly fetch the custom ref.
2. Compare the remote head with the locally observed head.
3. If the remote advanced, preserve the local ref, display the unseen events
   and exact remote head, and stop.
4. The agent reviews the events and retries with
   `--reviewed-head <exact-head>`. The writer then advances the local ref and
   records that head in the new event.
5. Read the current event and create the next event with that parent.
6. Create the blob, tree, and commit locally.
7. Push with an explicit expected value:

   ```bash
   git push \
     --force-with-lease=<ref>:<expected-head> \
     origin <new-ledger-commit>:<ref>
   ```

8. If the lease fails, fetch and display the unseen events, then stop for the
   same reconciliation step.
9. If a network result is ambiguous, search for the stable event ID before
   retrying.

The lease is compare-and-swap. The new commit is also a descendant of the
expected head, so normal fast-forward rules preserve every accepted event.
Never use an unqualified `--force`.

After reconciliation, the agent appends a fresh event and uses
`resolves_event_ids` for each overlapping prior event, stating whether it
changed, confirmed, or did not affect the implementation. The writer rejects
unknown event IDs and missing dispositions before creating a commit.
Cross-unit resolutions are valid for shared constraints and architecture
effects. This separates "serialized after" from "informed by."

`start --remote <remote>` is the synchronization boundary. It publishes a
local-only chain when the remote is missing or behind, fast-forwards a local
ref when the remote is ahead, and refuses divergent histories. When it advances
the local ref, it prints every unseen event; its `--events` limit applies only
when no synchronization occurred. Other remote-aware read commands refuse to
advance a missing or lagging local ref.

The GitHub REST update endpoint with `force: false` also rejected stale sibling
commits in eight simultaneous races. It does not accept an explicit old SHA,
so the Git transport lease is the clearer primary write protocol.

## Code Linkage

Code commits use trailers:

```text
Handover-Ref: refs/dispatches/v1/pr/123
Handover-Head: 4a1d...
Handover-Unit: checkout-discount-validation
```

`Handover-Head` is immutable even as the ref advances. It records the ledger
known to that code commit. `Handover-Unit` supports later semantic regrouping.

Observed behavior:

| Operation | Result |
| --- | --- |
| `git commit --amend --no-edit` | trailers preserved |
| `git rebase` | trailers preserved |
| local interactive squash | text preserved, only final trailer block parsed |
| GitHub default squash merge | text preserved, only final trailer block parsed |
| GitHub PR commits REST response | full trailer text visible |

After a squash, write one final trailer block containing the final
`Handover-Head` and every resulting change unit. Repository squash-message
settings may change what GitHub retains, so CI must validate the final commit
rather than assume individual trailers survive.

## GitHub Validation

Tested on GitHub.com on June 17, 2026 using `gh` 2.94.0 and the REST Git
database API:

| Capability | Result |
| --- | --- |
| Create custom ref with `gh api` | works |
| Get exact custom ref | works |
| List matching custom refs | works |
| Fast-forward update with `force: false` | works |
| Concurrent stale sibling update | rejected |
| Delete custom ref | works |
| `git ls-remote` | advertises the ref |
| explicit `git fetch` | works |
| normal clone default refspec | does not fetch it |
| GitHub branches API | custom ref absent |
| GitHub Actions `on: push` | no run for custom-ref-only push |

GitHub cannot create any ref in a repository with no branch, even when the
target object exists. Initialize the code repository first.

Relevant primary documentation:

- [GitHub REST references API](https://docs.github.com/en/rest/git/refs)
- [Git push and explicit leases](https://git-scm.com/docs/git-push)
- [GitHub rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)

## Limitations And Risks

- Custom refs are not fetched by the default clone refspec. Every consumer must
  explicitly fetch or use the Git database API.
- Branch protection and branch/tag rulesets do not target the custom namespace.
  Any credential with Contents write permission can force-update or delete it.
- A custom-ref-only push did not trigger a normal Actions `push` workflow.
  Validate the ledger during code pushes, pull requests, scheduled jobs, or an
  external GitHub App workflow.
- GitHub exposes no custom-ref reflog through the tested APIs. A destructive
  rewrite can eventually make displaced objects unreachable.
- GitHub PRs do not discover a ledger automatically. Trailers, PR metadata, or
  a check-run convention must provide the ref and expected head.
- Fork contributors normally cannot write custom refs in the upstream
  repository. A GitHub App or ingestion service is needed for untrusted forks.
- Ledger content is untrusted input. Review agents must verify it against the
  exact diff, tests, and repository state.
- High event volume creates many small Git objects. Retention, compaction, and
  pagination need measurement before production use.
- Concurrent writers should use separate clones or worktrees. If two processes
  advance the same local ledger ref during one push, the prototype preserves
  both tips and reports the accepted remote SHA, but leaves explicit divergence
  reconciliation to the operator.

## Validation Policy

A pre-push or PR check should:

1. parse every changed code commit's trailers
2. fetch each referenced ledger head
3. verify schema, parent links, event ID uniqueness, and visibility
4. require trailer heads to be ancestors of the advertised current ledger
5. identify changed files with no rationale and claims with no supporting diff
6. fail on unresolved test failures or acknowledged risks unless explicitly
   waived
7. verify each resolution points backward to an existing event and inspect
   whether overlapping concurrent events received a semantic resolution,
   including valid cross-unit effects
8. keep resolved warnings visible with their disposition and resolving claim

The ledger is append-only by convention and writer protocol, not by GitHub
server-side protection. Production deployment should use a narrowly scoped
GitHub App and make destructive ref operations unavailable to normal agents.
