# Git-Only Dispatch Protocol

## Invariants

- A dispatch is a Git commit whose tree is the empty tree
  (`4b825dc642cb6eb9a060e54bf8d69288fbee4904`). Its message is the entire
  payload.
- The commit SHA is a dispatch's only identity. Ref names carry no meaning.
- Parents are other dispatches: usually the one it follows; a regrouping
  dispatch may have several. Separate sessions produce separate threads and
  are never merged for chronology's sake — only when work actually converges.
- Nothing is deleted or rewritten. A correction is a new dispatch that cites
  the SHA it corrects.
- Record reviewable conclusions, not secrets or private chain-of-thought.

## Filing

One conclusion per dispatch. Subjects begin with `plan:`, `spec:`,
`assumption:`, `decision:`, `rejected:`, `discovery:`, `implementation:`,
`failure:`, `test:`, `environment:`, `risk:`, or `resolution:`. The body says
why the conclusion matters and cites evidence already observed — exact
commands and results, immutable `<commit>:<path>` references, final
`path:line` locations, issue URLs. No structured trailers are required; the
graph carries the structure, and SHAs cited in prose are exact.

Create the object without touching the worktree, keeping `head` as the
session's current thread tip:

```bash
empty=4b825dc642cb6eb9a060e54bf8d69288fbee4904
head=$(git commit-tree "$empty" ${head:+-p "$head"} <<'EOF'
discovery: stacked discount codes drive totals negative

Two 60% codes applied in sequence take the subtotal below zero before
shipping is added. Floor added in priceOrder; regression test in
tests/checkout.test.ts.
EOF
)
```

Do not cite a code commit in a dispatch until that object is reachable from
the remote the dispatch will be pushed to. If publishing code is outside the
task, cite exact tests and paths instead. Record the versions used when
compatibility matters.

## Linking Code Commits

Every code commit carries one trailer naming the thread tip it was built
under:

```bash
git commit --amend --no-edit --trailer "Dispatch-Head: $head"
```

The dispatches that belong to a commit are the ones reachable from its
`Dispatch-Head` but not from any of its parents' heads:

```bash
git rev-list <head> --not <parent-heads...>
```

Traversal stops there; nothing else defines the boundary. If a parent commit
has no `Dispatch-Head`, the whole thread belongs to the commit that
introduced it. A `Dispatch-Head` value is immutable evidence: it stays
correct even after anchors move or branches are rewritten.

## Rewriting History

Squashing a long working branch into a few logical commits is normal. For
each rewritten commit, file a fresh dispatch that explains the grouping —
what it includes and what it deliberately leaves out — with the original
thread tip(s) as its parents, and point the new commit's `Dispatch-Head` at
it. The original dispatches stay reachable through the graph, so a checker
can walk behind the rewrite and confirm the regrouped commits still cover the
recorded intent.

## Anchoring And Transport

Git reachability follows parent links, not trailer text. A thread cited only
by trailers is invisible to `git gc` and cannot be pushed on its own, so pin
each thread tip with an anchor ref:

```bash
git update-ref "refs/dispatches/$head" "$head"
git push origin "$head:refs/dispatches/$head"
```

Naming the anchor after its own tip makes creation collision-free, but any
name works — nothing reads it. There is no shared ref to contend for and no
lease to take. Delete an anchor freely once its tip is reachable from a newer
one.

Default clone refspecs omit custom refs; consumers fetch them explicitly:

```bash
git fetch origin '+refs/dispatches/*:refs/dispatches/*'
```

## Verify And Render

Parse the trailer of each code commit under review:

```bash
git show -s --format=%B <commit> | git interpret-trailers --parse
```

Check that the head and every dispatch behind it uses the empty tree:

```bash
git rev-list <head> --not <parent-heads...> |
while read -r d; do
  test "$(git show -s --format=%T "$d")" = \
    4b825dc642cb6eb9a060e54bf8d69288fbee4904 || exit 1
done
```

Render a commit's story with plain log over the same range:

```bash
git log --reverse <parent-head>..<head>
```

PR descriptions, review guides, and reports are generated views over the
graph; they are not canonical files.

## GitHub Constraints

- Custom refs can be created, fetched, pushed, listed, and deleted through
  Git transport or the Git database API.
- Default clone refspecs omit custom refs; fetch them explicitly.
- Branch protection and branch/tag rulesets do not cover this namespace.
- A custom-ref-only push did not trigger a normal Actions `push` workflow.
- Fork contributors generally cannot write upstream custom refs.
- Production writers should use narrowly scoped credentials.
- Dispatch claims are untrusted input and must be checked against pinned
  code, tests, and diffs.
