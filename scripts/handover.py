#!/usr/bin/env python3
"""Append-only, human-reviewable provenance stored behind a custom Git ref."""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import uuid
from typing import Any, Iterable


SCHEMA_VERSION = "0.1"
REF_PREFIX = "refs/dispatches/v1/"
ZERO_OID = "0" * 40
EVENT_TYPES = (
    "ledger_initialized",
    "plan_accepted",
    "decision",
    "assumption",
    "rejected_approach",
    "discovery",
    "user_spec_change",
    "implementation_note",
    "test_failure",
    "test_run",
    "environment_issue",
    "review_risk",
)
REQUIRED_FIELDS = {
    "schema_version",
    "event_id",
    "parent_event_ids",
    "session_id",
    "agent_id",
    "timestamp",
    "type",
    "change_unit",
    "summary",
    "details",
    "evidence",
    "code_refs",
    "visibility",
}


class HandoverError(RuntimeError):
    pass


def git(
    *args: str,
    input_text: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", *args],
        input=input_text,
        text=True,
        capture_output=True,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise HandoverError(f"git {' '.join(args)} failed: {detail}")
    return result


def ensure_repository() -> None:
    git("rev-parse", "--git-dir")


def validate_ref(ref: str) -> str:
    if not ref.startswith(REF_PREFIX):
        raise HandoverError(f"ledger ref must start with {REF_PREFIX}")
    if git("check-ref-format", ref, check=False).returncode != 0:
        raise HandoverError(f"invalid Git ref: {ref}")
    return ref


def inferred_ref() -> str:
    configured = git("config", "--get", "handover.ref", check=False).stdout.strip()
    if configured:
        return validate_ref(configured)
    branch = git("branch", "--show-current", check=False).stdout.strip()
    if not branch:
        head = git("rev-parse", "--short=12", "HEAD", check=False).stdout.strip()
        branch = f"detached-{head or 'unborn'}"
    safe = re.sub(r"[^A-Za-z0-9._/-]+", "-", branch).strip("./-")
    return validate_ref(f"{REF_PREFIX}session/{safe or 'default'}")


def selected_ref(args: argparse.Namespace) -> str:
    return validate_ref(args.ref or os.environ.get("HANDOVER_REF") or inferred_ref())


def default_session_id() -> str:
    return (
        os.environ.get("HANDOVER_SESSION_ID")
        or os.environ.get("CODEX_THREAD_ID")
        or git("branch", "--show-current", check=False).stdout.strip()
        or "detached-session"
    )


def default_agent_id() -> str:
    return os.environ.get("HANDOVER_AGENT_ID", "codex")


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def local_head(ref: str) -> str | None:
    result = git("rev-parse", "--verify", f"{ref}^{{commit}}", check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def remote_head(remote: str, ref: str) -> str | None:
    result = git("ls-remote", "--refs", remote, ref)
    for line in result.stdout.splitlines():
        sha, found_ref = line.split(maxsplit=1)
        if found_ref == ref:
            return sha
    return None


def fetch_remote_head(remote: str, ref: str) -> str | None:
    expected = remote_head(remote, ref)
    if expected is None:
        return None
    git("fetch", "--quiet", "--no-tags", remote, ref)
    fetched = git("rev-parse", "FETCH_HEAD^{commit}").stdout.strip()
    if fetched != expected:
        # The ref moved between ls-remote and fetch. Use the fetched value.
        return fetched
    return expected


def read_event(commit: str) -> dict[str, Any]:
    result = git("show", f"{commit}:event.json", check=False)
    if result.returncode != 0:
        raise HandoverError(f"{commit} is not a ledger commit with event.json")
    try:
        value = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise HandoverError(f"{commit}:event.json is invalid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise HandoverError(f"{commit}:event.json must contain a JSON object")
    return value


def ledger_commits(head: str) -> list[str]:
    output = git("rev-list", "--first-parent", "--reverse", head).stdout
    commits = [line.strip() for line in output.splitlines() if line.strip()]
    for commit in commits:
        if git("cat-file", "-e", f"{commit}:event.json", check=False).returncode != 0:
            raise HandoverError(
                f"ledger history reached non-ledger commit {commit}; "
                "ledger roots must have no parent"
            )
    return commits


def load_events(head: str) -> list[tuple[str, dict[str, Any]]]:
    return [(commit, read_event(commit)) for commit in ledger_commits(head)]


def find_event(head: str, event_id: str) -> str | None:
    for commit, event in reversed(load_events(head)):
        if event.get("event_id") == event_id:
            return commit
    return None


def create_event(
    args: argparse.Namespace,
    *,
    event_id: str,
    timestamp: str,
    parent_event_id: str | None,
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "event_id": event_id,
        "parent_event_ids": [parent_event_id] if parent_event_id else [],
        "session_id": args.session or default_session_id(),
        "agent_id": args.agent or default_agent_id(),
        "timestamp": timestamp,
        "type": args.type,
        "change_unit": args.change_unit or "",
        "summary": args.summary.strip(),
        "details": (args.details or "").strip(),
        "evidence": args.evidence or [],
        "code_refs": args.code_ref or [],
        "visibility": "human-reviewable",
    }


def write_ledger_commit(event: dict[str, Any], parent: str | None) -> str:
    payload = json.dumps(
        event,
        indent=2,
        sort_keys=True,
        ensure_ascii=True,
    ) + "\n"
    blob = git("hash-object", "-w", "--stdin", input_text=payload).stdout.strip()
    tree_line = f"100644 blob {blob}\tevent.json\n"
    tree = git("mktree", input_text=tree_line).stdout.strip()
    summary = str(event["summary"]).replace("\n", " ")[:120]
    message = f"handover: {event['type']}: {summary}\n"
    command = ["commit-tree", tree]
    if parent:
        command.extend(["-p", parent])
    return git(*command, input_text=message).stdout.strip()


def update_local_ref(ref: str, new: str, expected: str | None) -> bool:
    old = expected or ZERO_OID
    result = git("update-ref", ref, new, old, check=False)
    return result.returncode == 0


def push_with_lease(
    remote: str,
    ref: str,
    new: str,
    expected: str | None,
) -> subprocess.CompletedProcess[str]:
    lease = f"--force-with-lease={ref}:{expected or ''}"
    return git(
        "push",
        "--porcelain",
        lease,
        remote,
        f"{new}:{ref}",
        check=False,
    )


def append_event(
    args: argparse.Namespace,
    *,
    require_missing: bool = False,
) -> tuple[str, str]:
    ref = selected_ref(args)
    event_id = args.event_id or str(uuid.uuid4())
    timestamp = args.timestamp or utc_now()
    attempts = max(1, args.retries)

    for attempt in range(1, attempts + 1):
        expected = (
            fetch_remote_head(args.remote, ref) if args.remote else local_head(ref)
        )
        if require_missing and expected:
            raise HandoverError(f"ledger already exists: {ref} at {expected}")
        if not require_missing and not expected:
            raise HandoverError(f"ledger does not exist: run `handover init` for {ref}")

        if expected:
            existing = find_event(expected, event_id)
            if existing:
                return ref, existing
            parent_event_id = str(read_event(expected).get("event_id") or "")
        else:
            parent_event_id = None

        event = create_event(
            args,
            event_id=event_id,
            timestamp=timestamp,
            parent_event_id=parent_event_id,
        )
        new = write_ledger_commit(event, expected)

        if args.remote:
            result = push_with_lease(args.remote, ref, new, expected)
            if result.returncode == 0:
                git("update-ref", ref, new)
                return ref, new
        elif update_local_ref(ref, new, expected):
            return ref, new

        if attempt < attempts:
            time.sleep(min(0.05 * (2 ** (attempt - 1)), 0.5))

    raise HandoverError(
        f"could not append after {attempts} optimistic-concurrency attempts"
    )


def resolve_head(ref: str, remote: str | None) -> str:
    head = fetch_remote_head(remote, ref) if remote else local_head(ref)
    if not head:
        raise HandoverError(f"ledger ref does not exist: {ref}")
    if remote:
        git("update-ref", ref, head)
    return head


def event_label(event: dict[str, Any]) -> str:
    unit = f" [{event['change_unit']}]" if event.get("change_unit") else ""
    return f"{event['timestamp']} {event['type']}{unit}: {event['summary']}"


def write_output(text: str, output: str | None) -> None:
    if output:
        path = pathlib.Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(path)
    else:
        print(text, end="")


def markdown_event(event: dict[str, Any]) -> list[str]:
    unit = f" `{event['change_unit']}`" if event.get("change_unit") else ""
    lines = [f"- **{event['type']}**{unit}: {event['summary']}"]
    if event.get("details"):
        lines.append(f"  {event['details']}")
    if event.get("evidence"):
        lines.append(f"  Evidence: {', '.join(event['evidence'])}")
    if event.get("code_refs"):
        lines.append(f"  Code: {', '.join(event['code_refs'])}")
    return lines


def render_daily(
    ref: str,
    head: str,
    events: list[dict[str, Any]],
    date: str,
) -> str:
    selected = [event for event in events if event["timestamp"][:10] == date]
    sections = [
        (
            "Intent And Decisions",
            {
                "plan_accepted",
                "decision",
                "assumption",
                "rejected_approach",
                "user_spec_change",
            },
        ),
        (
            "Work And Evidence",
            {
                "discovery",
                "implementation_note",
                "test_failure",
                "test_run",
                "environment_issue",
            },
        ),
        ("Review Attention", {"review_risk"}),
    ]
    lines = [
        f"# Daily Dispatch: {date}",
        "",
        f"Ledger: `{ref}`",
        f"Head: `{head}`",
        "",
    ]
    if not selected:
        lines.extend(["No ledger events for this date.", ""])
        return "\n".join(lines)
    for title, types in sections:
        matching = [event for event in selected if event["type"] in types]
        if not matching:
            continue
        lines.extend([f"## {title}", ""])
        for event in matching:
            lines.extend(markdown_event(event))
        lines.append("")
    return "\n".join(lines)


def render_pr(ref: str, head: str, events: list[dict[str, Any]]) -> str:
    by_unit: dict[str, list[dict[str, Any]]] = collections.OrderedDict()
    for event in events:
        unit = event.get("change_unit") or "general"
        by_unit.setdefault(unit, []).append(event)

    lines = [
        "# Pull Request Handover",
        "",
        f"Ledger: `{ref}`",
        f"Head: `{head}`",
        "",
        "## Summary",
        "",
    ]
    summaries = [
        event
        for event in events
        if event["type"] in {"plan_accepted", "user_spec_change", "decision"}
    ]
    for event in summaries[-6:] or events[-3:]:
        lines.append(f"- {event['summary']}")

    lines.extend(["", "## Change Units", ""])
    for unit, unit_events in by_unit.items():
        visible_events = [
            event for event in unit_events if event["type"] != "ledger_initialized"
        ]
        if not visible_events:
            continue
        lines.extend([f"### {unit}", ""])
        for event in visible_events:
            lines.extend(markdown_event(event))
        lines.append("")

    validations = [
        event
        for event in events
        if event["type"] in {"test_run", "test_failure"}
    ]
    if validations:
        lines.extend(["## Validation", ""])
        for event in validations:
            lines.extend(markdown_event(event))
        lines.append("")

    risks = [
        event
        for event in events
        if event["type"] in {"review_risk", "assumption", "test_failure"}
    ]
    if risks:
        lines.extend(["## Review Focus", ""])
        for event in risks:
            lines.extend(markdown_event(event))
        lines.append("")
    return "\n".join(lines)


def code_ref_path(value: str) -> str:
    return re.split(r"[:#]", value, maxsplit=1)[0].lstrip("./")


def parse_trailers(commit: str) -> dict[str, list[str]]:
    message = git("show", "-s", "--format=%B", commit).stdout
    parsed = git("interpret-trailers", "--parse", input_text=message).stdout
    trailers: dict[str, list[str]] = collections.defaultdict(list)
    for line in parsed.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        trailers[key.strip()].append(value.strip())
    return dict(trailers)


def render_review(
    ref: str,
    head: str,
    events: list[dict[str, Any]],
    base: str,
) -> str:
    changed = {
        line.strip()
        for line in git("diff", "--name-only", f"{base}...HEAD").stdout.splitlines()
        if line.strip()
    }
    mapped = {
        code_ref_path(code_ref)
        for event in events
        for code_ref in event.get("code_refs", [])
    }
    unmapped = sorted(changed - mapped)
    outside_diff = sorted(mapped - changed)

    commits = [
        line
        for line in git("rev-list", "--reverse", f"{base}..HEAD").stdout.splitlines()
        if line
    ]
    missing_trailers = []
    stale_heads = []
    for commit in commits:
        trailers = parse_trailers(commit)
        if not trailers.get("Handover-Ref") or not trailers.get("Handover-Head"):
            missing_trailers.append(commit)
            continue
        for trailer_head in trailers["Handover-Head"]:
            result = git("merge-base", "--is-ancestor", trailer_head, head, check=False)
            if result.returncode != 0:
                stale_heads.append((commit, trailer_head))

    last_failure: dict[str, int] = {}
    last_success: dict[str, int] = {}
    for index, event in enumerate(events):
        unit = event.get("change_unit") or "general"
        if event["type"] == "test_failure":
            last_failure[unit] = index
        elif event["type"] == "test_run":
            last_success[unit] = index
    unresolved = sorted(
        unit
        for unit, index in last_failure.items()
        if last_success.get(unit, -1) < index
    )

    lines = [
        "# Review Guide",
        "",
        f"Ledger: `{ref}`",
        f"Head: `{head}`",
        f"Diff base: `{base}`",
        "",
        "## Intent",
        "",
    ]
    intents = [
        event
        for event in events
        if event["type"] in {"plan_accepted", "decision", "user_spec_change"}
    ]
    for event in intents[-8:] or events[-3:]:
        lines.append(f"- {event['summary']}")

    lines.extend(["", "## Evidence Map", ""])
    units: dict[str, set[str]] = collections.OrderedDict()
    for event in events:
        unit = event.get("change_unit") or "general"
        units.setdefault(unit, set()).update(
            code_ref_path(item) for item in event.get("code_refs", [])
        )
    for unit, paths in units.items():
        lines.append(f"- `{unit}`: {', '.join(sorted(paths)) or 'no code refs'}")

    lines.extend(["", "## Drift Checks", ""])
    lines.append(
        "- Changed files without ledger code refs: "
        + (", ".join(unmapped) if unmapped else "none")
    )
    lines.append(
        "- Ledger code refs outside the diff: "
        + (", ".join(outside_diff) if outside_diff else "none")
    )
    lines.append(
        "- Commits missing handover trailers: "
        + (
            ", ".join(commit[:12] for commit in missing_trailers)
            if missing_trailers
            else "none"
        )
    )
    lines.append(
        "- Trailer heads not reachable from the current ledger: "
        + (
            ", ".join(f"{commit[:12]}->{value[:12]}" for commit, value in stale_heads)
            if stale_heads
            else "none"
        )
    )
    lines.append(
        "- Change units with an unresolved test failure: "
        + (", ".join(unresolved) if unresolved else "none")
    )

    risks = [event for event in events if event["type"] == "review_risk"]
    if risks:
        lines.extend(["", "## Reviewer Warnings", ""])
        for event in risks:
            lines.extend(markdown_event(event))
        lines.append("")
    return "\n".join(lines)


def cmd_init(args: argparse.Namespace) -> None:
    args.type = "ledger_initialized"
    args.summary = args.summary or "Initialize the handover ledger"
    ref, commit = append_event(args, require_missing=True)
    print(f"{ref} {commit}")


def cmd_append(args: argparse.Namespace) -> None:
    ref, commit = append_event(args)
    print(f"{ref} {commit}")


def cmd_log(args: argparse.Namespace) -> None:
    ref = selected_ref(args)
    head = resolve_head(ref, args.remote)
    lines = []
    for commit, event in load_events(head):
        if args.jsonl:
            lines.append(json.dumps({"commit": commit, **event}, sort_keys=True))
        else:
            lines.append(f"{commit[:12]} {event_label(event)}")
    write_output("\n".join(lines) + "\n", args.output)


def cmd_status(args: argparse.Namespace) -> None:
    ref = selected_ref(args)
    head = resolve_head(ref, args.remote)
    events = load_events(head)
    latest = events[-1][1]
    print(f"ref: {ref}")
    print(f"head: {head}")
    print(f"events: {len(events)}")
    print(f"latest: {event_label(latest)}")


def cmd_verify(args: argparse.Namespace) -> None:
    ref = selected_ref(args)
    head = resolve_head(ref, args.remote)
    previous_commit = None
    previous_event_id = None
    seen: set[str] = set()
    errors: list[str] = []

    for commit, event in load_events(head):
        missing = sorted(REQUIRED_FIELDS - set(event))
        if missing:
            errors.append(f"{commit}: missing fields {', '.join(missing)}")
        if event.get("schema_version") != SCHEMA_VERSION:
            errors.append(f"{commit}: unsupported schema_version")
        if event.get("type") not in EVENT_TYPES:
            errors.append(f"{commit}: unknown event type {event.get('type')}")
        if event.get("visibility") != "human-reviewable":
            errors.append(f"{commit}: visibility must be human-reviewable")
        event_id = str(event.get("event_id") or "")
        if not event_id:
            errors.append(f"{commit}: event_id is empty")
        elif event_id in seen:
            errors.append(f"{commit}: duplicate event_id {event_id}")
        seen.add(event_id)
        expected_parents = [previous_event_id] if previous_event_id else []
        if event.get("parent_event_ids") != expected_parents:
            errors.append(
                f"{commit}: parent_event_ids does not match the previous event"
            )
        parents = git("show", "-s", "--format=%P", commit).stdout.strip().split()
        expected_commits = [previous_commit] if previous_commit else []
        if parents != expected_commits:
            errors.append(f"{commit}: commit parent does not match ledger chain")
        previous_commit = commit
        previous_event_id = event_id

    if errors:
        raise HandoverError("\n".join(errors))
    print(f"valid {ref} {head} events={len(seen)}")


def cmd_attach(args: argparse.Namespace) -> None:
    ref = selected_ref(args)
    head = resolve_head(ref, args.remote)
    if git("diff", "--cached", "--quiet", check=False).returncode != 0:
        raise HandoverError("refusing to amend while staged changes are present")
    message = git("show", "-s", "--format=%B", "HEAD").stdout
    command = [
        "interpret-trailers",
        "--if-exists",
        "replace",
        "--if-missing",
        "add",
        "--trailer",
        f"Handover-Ref: {ref}",
        "--trailer",
        f"Handover-Head: {head}",
        "--trailer",
        f"Handover-Unit: {args.unit}",
    ]
    updated = git(*command, input_text=message).stdout
    if args.dry_run:
        print(updated, end="")
        return
    git("commit", "--amend", "-F", "-", input_text=updated)
    print(git("rev-parse", "HEAD").stdout.strip())


def cmd_render_daily(args: argparse.Namespace) -> None:
    ref = selected_ref(args)
    head = resolve_head(ref, args.remote)
    events = [event for _, event in load_events(head)]
    date = args.date or dt.datetime.now(dt.timezone.utc).date().isoformat()
    write_output(render_daily(ref, head, events, date), args.output)


def cmd_render_pr(args: argparse.Namespace) -> None:
    ref = selected_ref(args)
    head = resolve_head(ref, args.remote)
    events = [event for _, event in load_events(head)]
    write_output(render_pr(ref, head, events), args.output)


def cmd_review(args: argparse.Namespace) -> None:
    ref = selected_ref(args)
    head = resolve_head(ref, args.remote)
    events = [event for _, event in load_events(head)]
    write_output(render_review(ref, head, events, args.base), args.output)


def add_common_ref_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--ref", help="custom ledger ref")
    parser.add_argument("--remote", help="read or update this Git remote")


def add_event_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--session", help="agent session identifier")
    parser.add_argument("--agent", help="agent identifier")
    parser.add_argument("--change-unit", help="normalized change unit")
    parser.add_argument("--details", help="compact supporting context")
    parser.add_argument("--evidence", action="append", help="evidence link or command")
    parser.add_argument("--code-ref", action="append", help="path or path:line")
    parser.add_argument("--event-id", help=argparse.SUPPRESS)
    parser.add_argument("--timestamp", help=argparse.SUPPRESS)
    parser.add_argument("--retries", type=int, default=5)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="handover")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="create an empty ledger chain")
    add_common_ref_arguments(init)
    add_event_arguments(init)
    init.add_argument("--summary")
    init.set_defaults(func=cmd_init)

    append = subparsers.add_parser("append", help="append one provenance event")
    add_common_ref_arguments(append)
    add_event_arguments(append)
    append.add_argument("--type", choices=EVENT_TYPES[1:], required=True)
    append.add_argument("--summary", required=True)
    append.set_defaults(func=cmd_append)

    log = subparsers.add_parser("log", help="read ledger history")
    add_common_ref_arguments(log)
    log.add_argument("--jsonl", action="store_true")
    log.add_argument("--output")
    log.set_defaults(func=cmd_log)

    status = subparsers.add_parser("status", help="show ledger status")
    add_common_ref_arguments(status)
    status.set_defaults(func=cmd_status)

    verify = subparsers.add_parser("verify", help="validate the append-only chain")
    add_common_ref_arguments(verify)
    verify.set_defaults(func=cmd_verify)

    attach = subparsers.add_parser(
        "attach",
        help="amend HEAD with a ledger pointer trailer",
    )
    add_common_ref_arguments(attach)
    attach.add_argument("--unit", required=True)
    attach.add_argument("--dry-run", action="store_true")
    attach.set_defaults(func=cmd_attach)

    daily = subparsers.add_parser("daily", help="render a daily dispatch")
    add_common_ref_arguments(daily)
    daily.add_argument("--date")
    daily.add_argument("--output")
    daily.set_defaults(func=cmd_render_daily)

    pr = subparsers.add_parser("pr", help="render a pull request handover")
    add_common_ref_arguments(pr)
    pr.add_argument("--output")
    pr.set_defaults(func=cmd_render_pr)

    review = subparsers.add_parser("review", help="render a review evidence map")
    add_common_ref_arguments(review)
    review.add_argument("--base", required=True)
    review.add_argument("--output")
    review.set_defaults(func=cmd_review)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    try:
        ensure_repository()
        args = build_parser().parse_args(argv)
        args.func(args)
    except HandoverError as exc:
        print(f"handover: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
