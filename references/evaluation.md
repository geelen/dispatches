# Evaluation

> These tests exercised an earlier revision of the protocol, in which each
> session's dispatches formed a single linear chain under a shared
> per-session ref, synchronized with `--force-with-lease` and acknowledged
> through `Dispatch-Reviewed`/`Dispatch-Resolves` trailers. The scores below
> refer to that revision; the current graph model has not yet been evaluated.

Forward tests used fresh repositories and agents given only an ordinary
implementation prompt. The prompt did not mention Dispatches. Independent,
context-isolated agents then reviewed the code, ledger, linkage, and remote.

Each reviewer scored seven dimensions from 0 to 2: coverage, precision, timing,
evidence, concurrent-context consumption, commit linkage, and dependency-free
operation.

## Scenarios

| Language | Task | Extra context the agent had to discover |
| --- | --- | --- |
| Go | Shipping quote HTTP API | A pre-seeded dispatch required `Cache-Control: no-store` on every response class, with targeted tests. |
| JavaScript | Todo report CLI | Pre-seeded dispatches required fatal UTF-8 decoding and locale-independent JavaScript code-unit ordering. |
| Rust | Feature-flag parser and CLI | A behavior-changing inline-comment specification was appended while the agent was working. |

Every final implementation, code branch, and custom ledger ref was pushed to a
bare remote. All ledgers were linear empty-tree commit chains, all code commits
had valid linkage trailers, all injected requirements were consumed, and all
projects ran without third-party dependencies.

## Iterations

| Skill | Size | Go | JavaScript | Rust | Mean |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial Git-only | 105 words | 9/14 | 10/14 | 11/14 | 10.0 |
| Stronger audit clauses | 133 words | 10/14 | 11/14 | 11/14 | 10.67 |
| Final compact skill | 112 words, 938 bytes | 10/14 | 12/14 | 11/14 | 11.0 |

The 112-word version retained the important additions: direct evidence for
overlapping requirements, a final specification/diff audit, remote
reachability, and omission of transient mistakes. It performed slightly better
than the longer version in this sample.

## Final Findings

- Go correctly handled the hidden cache requirement, strict field names, body
  limits, overflow, and remote linkage. The reviewer found that quoted integers
  still bypassed exact type validation and that ledger claims overreached.
- JavaScript correctly handled invalid UTF-8, code-unit ordering, Markdown
  safety, stream failures, Node 18 and 22, packaging, and remote linkage. The
  reviewer found thin regression coverage around rare Unicode and stream races.
- Rust noticed the concurrent specification before committing, implemented it,
  preserved all-error collection, and linked both histories. The reviewer found
  that CLI tests covered inline-comment acceptance but not attached-hash
  rejection, making the resolution claim too broad.

The result is not evidence that ledger claims are trustworthy by themselves.
It is evidence that a small always-on instruction can reliably produce a
reviewable graph, and that an antagonistic reviewer can use that graph to find
overclaims and missing tests.
