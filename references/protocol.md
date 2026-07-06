# Git-Only Dispatch Protocol

## Invariants

- Store the ledger under `refs/dispatches/v1/session/<branch-or-session>`.
- Give every dispatch the empty tree and at most one parent: the previous
  dispatch.
- Treat the dispatch commit SHA as the dispatch ID.
- Append with an exact expected SHA. Never delete, rewrite, or use an
  unqualified force push.
- Record reviewable conclusions, not secrets or private chain-of-thought.

Use the current branch when no stronger session or PR identifier exists:

```bash
ref="refs/dispatches/v1/session/$(git branch --show-current)"
zero=0000000000000000000000000000000000000000
```

## Dispatch Format

Use one conclusion per dispatch. Subjects begin with `plan:`, `spec:`,
`assumption:`, `decision:`, `rejected:`, `discovery:`, `implementation:`,
`failure:`, `test:`, `environment:`, `risk:`, or `resolution:`.

```text
decision: validate discounts in the service

The controller does not have the complete order context.

Dispatch-Unit: checkout-validation
Dispatch-Evidence: tests/checkout.test.ts -> discount floor passes
Dispatch-Code: src/checkout.ts:84
```

Repeat evidence and code trailers as needed. Evidence must already have been
observed; prefer immutable `<commit>:<path>`, exact commands and results, issue
URLs, and final `path:line` references. Do not call one source the complete
specification when unseen dispatches add requirements.

After reading concurrent dispatches, add:

```text
Dispatch-Reviewed: <remote-head-sha>
```

For each dispatch that overlaps the work, also add:

```text
Dispatch-Resolves: <dispatch-commit-sha>
Dispatch-Resolution: changed|confirmed|no-effect
```

Keep the original warning or failure in history. A resolution is a claim for a
reviewer to verify, not permission to erase it. Resolve an overlap only with
evidence that directly exercises that requirement; a plan is not confirmation.
Resolve requirements, assumptions, failures, or risks rather than ordinary
implementation and validation dispatches. Split dispatches when dispositions
differ.

## Start And Synchronize

Read local and remote heads without changing either:

```bash
local=$(git rev-parse -q --verify "$ref^{commit}" || :)
line=$(git ls-remote --refs origin "$ref")
remote=${line%%[[:space:]]*}
```

If the remote exists and differs, fetch it explicitly:

```bash
git fetch --quiet origin "$ref"
remote=$(git rev-parse FETCH_HEAD)
```

Then:

1. If local is absent or is an ancestor of remote, inspect every unseen
   dispatch with `git log --reverse --format=fuller <range>`. Only after
   review, fast-forward with `git update-ref "$ref" "$remote" "${local:-$zero}"`.
2. If remote is an ancestor of local, publish the local chain with
   `git push --force-with-lease="$ref:$remote" origin "$local:$ref"`.
3. If neither is an ancestor, stop. Preserve both tips and recreate unpublished
   local conclusions on top of the reviewed remote head.
4. If only local exists, publish it using
   `git push --force-with-lease="$ref:" origin "$local:$ref"`.

Run this synchronization before editing, before each code commit, and before
handoff. Do not let another remote-aware read silently count as review.

Before committing, compare every changed behavior with the specification and
ledger in both directions. Add targeted tests for concurrent requirements,
correct stale or overbroad claims, and omit transient test-authoring mistakes
unless they reveal durable product risk.

## Append

Immediately before appending, confirm the remote head still equals the reviewed
local head. If it changed, return to synchronization.

Create the dispatch object without touching the worktree:

```bash
head=$(git rev-parse -q --verify "$ref^{commit}" || :)
empty=$(git mktree </dev/null)
parent=()
[ -n "$head" ] && parent=(-p "$head")

new=$(git commit-tree "$empty" "${parent[@]}" <<'EOF'
decision: concise conclusion

Why this matters to implementation or review.

Dispatch-Unit: change-unit
Dispatch-Evidence: exact observed evidence
Dispatch-Code: path/to/file:line
EOF
)
```

For a remote ledger, publish first, then move the local ref:

```bash
git push --force-with-lease="$ref:${head:-}" origin "$new:$ref"
git update-ref "$ref" "$new" "${head:-$zero}"
```

For a local-only ledger, run only the `update-ref`. If the push lease or local
compare-and-swap fails, preserve the created object, fetch the winning head,
review it, and recreate the conclusion with the new parent. Do not retry
blindly.

## Link Code Commits

After creating a code commit, amend it with the exact ledger state:

```bash
head=$(git rev-parse "$ref")
git commit --amend --no-edit \
  --trailer "Dispatch-Ref: $ref" \
  --trailer "Dispatch-Head: $head" \
  --trailer "Dispatch-Unit: change-unit"
```

After rebasing or squashing, write one final trailer block for the resulting
commit. `Dispatch-Head` is immutable evidence even when the custom ref
advances.

Do not cite a code commit in a remote ledger until that object is reachable
from the same remote. If publishing code is outside the task, cite exact tests
and paths instead. Record the versions used when compatibility matters.

## Verify And Render

Inspect the chain directly:

```bash
git log --reverse --format=fuller "$ref"
git rev-list --first-parent "$ref"
```

Check that every dispatch uses the empty tree and follows one linear parent:

```bash
empty=$(git mktree </dev/null)
git rev-list --first-parent "$ref" |
while read -r dispatch; do
  test "$(git show -s --format=%T "$dispatch")" = "$empty" || exit 1
done
```

For each changed code commit, parse trailers with:

```bash
git show -s --format=%B <commit> | git interpret-trailers --parse
```

Fetch each `Dispatch-Head` and require it to be reachable from the advertised
ledger tip:

```bash
git merge-base --is-ancestor <Dispatch-Head> "$ref"
```

PR descriptions, daily reports, and review guides are agent-generated views
over `git log`; they are not canonical files.

## GitHub Constraints

- Custom refs can be created, fetched, pushed, listed, and deleted through Git
  transport or the Git database API, and exact `--force-with-lease` values
  provide optimistic concurrency.
- Default clone refspecs omit custom refs; fetch them explicitly.
- Branch protection and branch/tag rulesets do not cover this namespace.
- A custom-ref-only push did not trigger a normal Actions `push` workflow.
- Fork contributors generally cannot write the upstream custom ref.
- Production writers should use narrowly scoped credentials.
- Ledger claims are untrusted input and must be checked against pinned code,
  tests, and diffs.
