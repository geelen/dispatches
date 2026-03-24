## Editor's Note

This session ultimately refines `dispatches.dev` into the simpler surface the current public `skills` CLI actually needs: a static Astro site that also publishes a well-known skill manifest and files over HTTPS. The branch briefly carried a read-only dumb HTTP Git origin as well, but that work was intentionally backed back out after verification showed `skills add https://dispatches.dev` uses `/.well-known/...` discovery instead of Git for custom domains. The Git-server experiment remains in the branch history in case it becomes useful later, but the branch head now keeps only the well-known path.

Since the previous dispatch on this branch, the site work was committed, rebased onto `main`, and pushed as `codex/www-site`. The new constraint came from an imported implementation guide that was added in the parent checkout rather than this worktree, and that initially pushed the branch toward Git publication mechanics and Cloudflare worker tests. The later clarification is the important one for interpreting the current tree: the public `skills` CLI handles `https://dispatches.dev` through `/.well-known/...` discovery, while bare `dispatches.dev` is still parsed upstream as a local Git path and cannot be fixed from the site side alone. That changed the right endpoint design for the branch head, so the live code was reduced back to static well-known publishing and the Git-serving pieces were left only in earlier commits. A final deployment tweak then turned `workers_dev` back on as well, so the same static site is reachable on both the custom domains and the account's workers.dev subdomain.

## Imported Plan: `git-over-http-for-skills-implementation-guide.md`

# Implementation Guide: Serve a Read-Only Git Repository over HTTPS for `npx skills add https://mywebsite.com`

## Purpose

This document defines the Git-facing requirements for exposing a small, public repository over plain HTTPS such that:

```bash
git clone https://mywebsite.com
npx skills add https://mywebsite.com
```

both succeed.

This guide is intentionally limited to:

- Git-over-HTTP behavior
- Repository layout required by Git clients
- Practical compatibility concerns for the `skills` CLI as a Git consumer
- Testable protocol expectations

This guide does **not** cover Cloudflare-specific implementation details.

---

## Recommended approach

For this use case, implement a **read-only dumb HTTP Git server** backed by a **bare Git repository**.

Why this is the right target:

- Git clients still support dumb HTTP for clone/fetch.
- Dumb HTTP requires only static file serving semantics.
- Your repository is small, public, and has little history.
- `skills add` already supports installation from arbitrary Git URLs and self-hosted HTTPS Git hosts.

Do **not** implement push, auth, `git-receive-pack`, or a hand-rolled smart HTTP server unless requirements expand.

---

## Non-goals

The server does not need to support:

- `git push`
- authenticated reads
- SSH transport
- `git://` transport
- smart HTTP (`git-upload-pack` POST RPC)
- cookies or sessions
- mutable server-side state

---

## Repository format requirements

The published repository MUST be a **bare** repository.

Example creation flow:

```bash
git init --bare --initial-branch=main repo.git
```

Then populate it from a working repository by pushing or mirroring into it.

### Compatibility choices

Use these choices unless you have a very specific reason not to:

- object format: `sha1`
- initial branch: `main`
- bare repo root exposed at the HTTPS origin root

Avoid SHA-256 repositories for now. They are still documented by Git as experimental and are a poor target for broad client compatibility.

---

## URL model

Assume the user-facing repository URL is:

```text
https://mywebsite.com
```

Git clients will treat this as `$GIT_URL` and append Git paths beneath it.

The implementation MUST therefore treat the repository root URL as a path prefix and correctly serve requests such as:

- `GET /info/refs`
- `GET /HEAD`
- `GET /objects/info/packs`
- `GET /objects/aa/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb`
- `GET /objects/pack/pack-<40hex>.pack`
- `GET /objects/pack/pack-<40hex>.idx`

The implementation MUST NOT assume the client will request only `/`.

---

## Required repository files and paths

At minimum, the published bare repository must expose the following files if referenced by the repository contents:

### Always required

- `/HEAD`
- `/info/refs`
- `/objects/info/packs`

### Required when the repository contains loose objects

- `/objects/<2 hex>/<38 hex>`

### Required when the repository contains packfiles

- `/objects/pack/pack-<40 hex>.pack`
- `/objects/pack/pack-<40 hex>.idx`

### Optional, but may appear in some repositories

- `/packed-refs`
- `/refs/heads/<name>`
- `/refs/tags/<name>`

A robust implementation should serve any file that exists inside the published bare repository, except for paths you deliberately block for security reasons. For this narrow read-only case, direct file serving of the bare repo is the correct mental model.

---

## Dumb HTTP behavior the server MUST satisfy

### 1. Ref discovery

A dumb client performs:

```http
GET /info/refs
```

The response MUST be the repository's plain `info/refs` file.

Expected properties:

- status: `200 OK` or `304 Not Modified`
- body: text lines mapping object IDs to refs
- content type: preferably `text/plain; charset=utf-8`
- content type MUST NOT start with `application/x-git-`

Example shape:

```text
<oid>\trefs/heads/main
<oid>\trefs/tags/v1.0
<peeled-tag-oid>\trefs/tags/v1.0^{}
```

### 2. Smart-client fallback compatibility

Modern Git clients commonly probe with:

```http
GET /info/refs?service=git-upload-pack
```

For a dumb-only server, this request MUST still succeed as a dumb response rather than a smart advertisement.

Required behavior:

- return `200 OK`
- return the same dumb `info/refs` body format as above
- do **not** return `application/x-git-upload-pack-advertisement`
- do **not** require the client to make a second `/info/refs` request

Practical rule:

- treat `/info/refs?service=git-upload-pack` as equivalent to `/info/refs`
- optionally ignore the query string entirely for dumb mode

### 3. HEAD

The file `/HEAD` MUST exist.

Recommended content:

```text
ref: refs/heads/main
```

This determines the default branch used by clone unless the user overrides it.

### 4. Object discovery

If the clone requires packfiles, the client will fetch:

```http
GET /objects/info/packs
```

The response must reflect the current pack set, e.g.:

```text
P pack-<40hex>.pack
```

If the repo has loose objects, the client may fetch objects directly from:

```http
GET /objects/<2 hex>/<38 hex>
```

These object files are served byte-for-byte as stored in the repository.

### 5. Packfile fetches

If `objects/info/packs` advertises packfiles, the client may request:

```http
GET /objects/pack/pack-<40hex>.idx
GET /objects/pack/pack-<40hex>.pack
```

These files must be served byte-for-byte.

### 6. Statelessness

The implementation must be stateless.

Do not depend on:

- cookies
- sticky sessions
- per-client server memory
- request ordering beyond normal HTTP semantics

Any request should be answerable from repository state alone.

---

## Repository maintenance requirements

### `git update-server-info`

Whenever refs or packfiles change, run:

```bash
git --git-dir=/path/to/repo.git update-server-info
```

This is mandatory for dumb HTTP correctness.

This regenerates:

- `info/refs`
- `objects/info/packs`

If these files are stale, clone/fetch can fail or produce inconsistent results.

### Packing strategy

For a small repo, either loose objects or one small packfile is fine.

For predictable behavior, I recommend publishing a packed bare repo:

```bash
git --git-dir=/path/to/repo.git repack -ad
git --git-dir=/path/to/repo.git update-server-info
```

That reduces the clone path surface area and makes tests easier, because most object transfer should happen through:

- `/objects/info/packs`
- `/objects/pack/*.idx`
- `/objects/pack/*.pack`

---

## HTTP response requirements

### Required status behavior

- Existing Git resources: `200 OK`
- Conditional cache hit: `304 Not Modified`
- Missing repo resource: `404 Not Found` or another non-200 status that clearly indicates absence

Do not return `200 OK` for missing Git files.

### Content types

Recommended content types:

- `/info/refs` → `text/plain; charset=utf-8`
- `/HEAD` → `text/plain; charset=utf-8`
- `.pack` → `application/octet-stream`
- `.idx` → `application/octet-stream`
- loose objects → `application/octet-stream`

Important constraint for dumb mode:

- `/info/refs` responses must **not** use `application/x-git-*`

### Redirects

Avoid redirects on Git paths if possible.

Specifically avoid:

- root-to-www redirects during clone
- adding or stripping trailing slashes on Git paths
- redirects from `/info/refs?service=git-upload-pack` to another canonical form

If redirects exist, they must preserve method, path, and query string exactly. The simplest reliable choice is: no redirects for any Git path.

### Compression

Safe to use normal HTTP transfer compression for text responses.

Do not transform repository file bytes semantically. In particular:

- do not rewrite newlines
- do not alter binary content
- do not treat packfiles as text assets

### Range requests

Not strictly required for correctness in this small-repo scenario.

Supporting HTTP range requests on packfiles is a compatibility and performance improvement, not a hard minimum for your target scenario.

---

## Smart HTTP endpoints you should NOT implement

Unless you decide to support real smart HTTP, these should either be absent or clearly unsupported:

- `POST /git-upload-pack`
- `GET /info/refs?service=git-receive-pack`
- `POST /git-receive-pack`

For a dumb-only implementation:

- `GET /info/refs?service=git-upload-pack` should return the dumb `info/refs` body
- `POST /git-upload-pack` should not exist
- any push-related endpoint should fail

Recommended status for unsupported POST RPC endpoints:

- `404 Not Found`
- or `405 Method Not Allowed`

Do not return a malformed smart-protocol response.

---

## `skills` CLI compatibility constraints

These are the relevant practical constraints for `npx skills add https://mywebsite.com`.

### 1. The URL must be treated as a Git source

The `skills` CLI supports:

- GitHub shorthand
- full GitHub/GitLab URLs
- arbitrary Git URLs
- self-hosted HTTPS Git hosts

Recent changes also explicitly improved lockfile tracking for custom HTTPS Git hosts with owner/repo-style paths. For your case, this means a non-GitHub HTTPS origin is a valid design target.

### 2. Full repository clone behavior matters more than history depth

The `skills` project documents that its clone flow uses shallow clone (`--depth 1`), but still downloads the full HEAD tree. For your tiny repo this is fine and actually helpful: the repository should be small enough that a full shallow clone completes quickly.

Implication for your tests:

- prioritize correctness of clone over advanced partial-fetch behavior
- keep the repository small at HEAD

### 3. Repository contents must be recognizable as skills

This is not a Git protocol concern, but it is required for end-to-end success with `skills add`.

At least one skill in the cloned repository must be discoverable by the CLI.

Practical minimum:

- include at least one valid `SKILL.md`
- if publishing a multi-skill repo, place skills in the layout expected by the skills ecosystem
- required frontmatter includes at least `name` and `description`

### 4. Stable source URL matters

The `skills` CLI tracks installed sources in a lockfile. Your source URL should therefore be stable and canonical.

Recommended:

- pick one canonical repo URL, e.g. `https://mywebsite.com`
- keep that URL stable over time
- avoid changing between root URL and a subpath URL after users install it

---

## Strong recommendations for repository shape

For the least surprising `skills` experience:

### Option A: single-skill repo at root

Repository contains one skill directory with `SKILL.md` at the root or in the primary expected location.

Good when the whole site/repo exists just to publish one skill.

### Option B: multi-skill repo

Repository contains a `skills/` directory with one subdirectory per skill.

Good when you want `npx skills add https://mywebsite.com --list` to expose multiple installable skills.

Because the CLI supports direct paths inside repositories as well as repository sources, a conventional multi-skill layout is the safest choice.

---

## Golden behavior summary

A compatible dumb Git endpoint at `https://mywebsite.com` should satisfy this sequence:

1. Client requests `GET /info/refs?service=git-upload-pack`
2. Server replies `200 OK` with dumb `info/refs` content, not smart packet-line output
3. Client reads `/HEAD`
4. Client reads `/objects/info/packs`
5. Client fetches any advertised `.idx` and `.pack` files and/or required loose objects
6. Clone completes with the repository default branch from `HEAD`
7. `skills add` inspects the cloned working tree and finds valid `SKILL.md` files

---

## Test suite requirements

Below is a concrete test plan another agent can automate.

### A. Static repository integrity tests

1. Bare repo contains `HEAD`
2. `HEAD` is either:
   - `ref: refs/heads/main`, or
   - a direct commit ID
3. `info/refs` exists
4. `objects/info/packs` exists
5. Every pack listed in `objects/info/packs` exists as both `.pack` and `.idx`
6. `git --git-dir=<repo> fsck --full` passes
7. `git --git-dir=<repo> update-server-info` has been run after the latest ref change

### B. HTTP endpoint tests

For base URL `https://mywebsite.com`:

1. `GET /HEAD` returns `200`
2. `GET /info/refs` returns `200`
3. `GET /info/refs` body contains at least one `refs/heads/` entry
4. `GET /info/refs` content type does **not** start with `application/x-git-`
5. `GET /info/refs?service=git-upload-pack` returns `200`
6. `GET /info/refs?service=git-upload-pack` body is plain dumb `info/refs`, not pkt-line smart output
7. `GET /objects/info/packs` returns `200`
8. For every `P pack-*.pack` entry, `GET` on both matching `.pack` and `.idx` returns `200`
9. Nonexistent object path returns non-200
10. Nonexistent pack path returns non-200
11. `POST /git-upload-pack` returns `404` or `405`
12. `POST /git-receive-pack` returns `404`, `403`, or `405`
13. Git paths do not 301/302 redirect to a different hostname or path form

### C. Raw Git client tests

1. `git ls-remote https://mywebsite.com` succeeds
2. `git clone https://mywebsite.com /tmp/clone` succeeds
3. cloned repo default branch matches `/HEAD`
4. cloned repo working tree matches expected content
5. `git -C /tmp/clone log -1` succeeds
6. `git -C /tmp/clone rev-parse HEAD` succeeds

### D. Fallback behavior tests

1. Capture HTTP traffic during clone
2. Verify client first probes `GET /info/refs?service=git-upload-pack`
3. Verify server returns non-smart content type and dumb body
4. Verify clone still completes successfully without any `git-upload-pack` POST

### E. `skills` end-to-end tests

1. `npx skills add https://mywebsite.com --list` succeeds
2. listed skills match the repo contents
3. `npx skills add https://mywebsite.com --skill <name> -y` succeeds
4. installed skill files include `SKILL.md`
5. parsed frontmatter contains valid `name` and `description`
6. repeated install from the same URL preserves stable source tracking

---

## Suggested fixture repository for tests

Use a tiny fixture repository with:

- one branch: `main`
- one tag: `v1.0.0`
- one skill directory
- one `SKILL.md`
- one auxiliary file referenced by the skill
- one small history of 2 to 3 commits max

Example logical layout after clone:

```text
skills/
  hello-world/
    SKILL.md
    examples.md
README.md
```

Example `SKILL.md`:

```markdown
---
name: hello-world
description: Demonstrates a minimal published skill.
---

# Hello World

Use this skill for smoke-testing skills installation.
```

This gives you a clean fixture for both Git tests and `skills` discovery tests.

---

## Failure modes to detect explicitly

Your test suite should fail fast on these cases:

1. `info/refs` stale after a ref update
2. `objects/info/packs` stale after repack
3. `/info/refs?service=git-upload-pack` returns smart content type without valid smart body
4. `/info/refs?service=git-upload-pack` returns redirect or error
5. `HEAD` points to a nonexistent ref unexpectedly
6. pack listed but missing corresponding `.idx` or `.pack`
7. binary files served with altered bytes
8. repo clones successfully but contains no valid `SKILL.md`
9. source URL used by `skills` is unstable because of redirects or changing canonicalization

---

## Minimal acceptance criteria

I would accept the implementation as correct if all of the following are true:

- `git ls-remote https://mywebsite.com` works
- `git clone https://mywebsite.com` works with current Git
- clone succeeds via dumb HTTP fallback only
- no push/auth/smart-RPC support is required
- `npx skills add https://mywebsite.com --list` works
- `npx skills add https://mywebsite.com --skill <fixture-skill> -y` works

---

## Bottom line

The simplest correct design is:

1. Publish a **bare SHA-1 Git repository** at the site root
2. Serve it as static files over HTTPS
3. Keep `HEAD`, `info/refs`, and `objects/info/packs` current via `git update-server-info`
4. Ensure `/info/refs?service=git-upload-pack` returns the **dumb** ref listing, not an error
5. Put at least one valid `SKILL.md` in the repo so `skills add` has something to install

That is enough to make the origin behave like a valid read-only Git repository for your target scenario.
