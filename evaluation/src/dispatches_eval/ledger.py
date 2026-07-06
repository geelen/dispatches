from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .util import EvaluationError, sha256_file, sha256_text, write_json


EVENT_SUBJECT_PREFIXES = (
    "plan:",
    "spec:",
    "assumption:",
    "decision:",
    "rejected:",
    "discovery:",
    "implementation:",
    "failure:",
    "test:",
    "environment:",
    "risk:",
    "resolution:",
)


@dataclass(frozen=True)
class LedgerEvent:
    oid: str
    parent: str | None
    tree: str
    message: str
    trailers: dict[str, list[str]]

    def as_json(self) -> dict[str, Any]:
        return {
            "oid": self.oid,
            "parent": self.parent,
            "tree": self.tree,
            "message": self.message,
            "trailers": self.trailers,
        }


def _git(repository: Path, *arguments: str, input_text: str | None = None) -> str:
    result = subprocess.run(
        ["git", "-C", str(repository), *arguments],
        input=input_text,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise EvaluationError(f"git {' '.join(arguments)} failed: {detail}")
    return result.stdout


def validate_ref_name(ref: str) -> None:
    if not ref.startswith("refs/dispatches/v1/session/"):
        raise EvaluationError(f"Not a Dispatches v1 session ref: {ref}")
    result = subprocess.run(
        ["git", "check-ref-format", ref],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode != 0:
        raise EvaluationError(f"Invalid Dispatches ref: {ref}")


def _trailers(repository: Path, message: str) -> dict[str, list[str]]:
    parsed = _git(repository, "interpret-trailers", "--parse", input_text=message)
    values: dict[str, list[str]] = {}
    for line in parsed.splitlines():
        key, separator, value = line.partition(":")
        if separator:
            values.setdefault(key.strip(), []).append(value.strip())
    return values


def read_ledger(repository: Path, ref: str) -> list[LedgerEvent]:
    repository = repository.resolve()
    validate_ref_name(ref)
    _git(repository, "rev-parse", "--verify", f"{ref}^{{commit}}")
    empty_tree = _git(repository, "mktree", input_text="").strip()
    oids = _git(repository, "rev-list", "--reverse", ref).splitlines()
    if not oids:
        raise EvaluationError(f"Ledger {ref} is empty")

    events: list[LedgerEvent] = []
    previous: str | None = None
    for index, oid in enumerate(oids):
        metadata = _git(
            repository, "show", "-s", "--format=%T%n%P%n%B", oid
        ).splitlines()
        if len(metadata) < 2:
            raise EvaluationError(f"Cannot parse ledger event {oid}")
        tree = metadata[0]
        parents = metadata[1].split()
        message = "\n".join(metadata[2:]).rstrip() + "\n"
        subject = message.splitlines()[0] if message.splitlines() else ""
        if not any(
            subject.startswith(prefix) and subject[len(prefix) :].strip()
            for prefix in EVENT_SUBJECT_PREFIXES
        ):
            raise EvaluationError(
                f"Ledger event {oid} has unsupported subject: {subject!r}"
            )
        if tree != empty_tree:
            raise EvaluationError(f"Ledger event {oid} has non-empty tree {tree}")
        expected_parents = [] if index == 0 else [previous]
        if parents != expected_parents:
            raise EvaluationError(
                f"Ledger event {oid} parents {parents} do not continue the exact linear chain {expected_parents}"
            )
        event = LedgerEvent(
            oid=oid,
            parent=parents[0] if parents else None,
            tree=tree,
            message=message,
            trailers=_trailers(repository, message),
        )
        events.append(event)
        previous = oid
    return events


def export_ledger(
    repository: Path, ref: str, output: Path, *, skill_path: Path
) -> dict[str, Any]:
    """Validate and preserve one exact ledger ref without inspecting sibling refs."""
    events = read_ledger(repository, ref)
    output.mkdir(parents=True, exist_ok=True)
    events_path = output / "events.jsonl"
    events_path.write_text(
        "".join(
            __import__("json").dumps(
                event.as_json(), ensure_ascii=False, sort_keys=True
            )
            + "\n"
            for event in events
        ),
        encoding="utf-8",
    )
    bundle_path = output / "objects.bundle"
    _git(repository, "bundle", "create", str(bundle_path), ref)
    manifest = {
        "schemaVersion": 1,
        "ref": ref,
        "head": events[-1].oid,
        "eventCount": len(events),
        "emptyTree": events[-1].tree,
        "eventsSha256": sha256_file(events_path),
        "bundleSha256": sha256_file(bundle_path),
        "skillSha256": sha256_file(skill_path),
        "normalizationSha256": sha256_text("dispatches-eval-ledger-v1"),
    }
    write_json(output / "manifest.json", manifest)
    return manifest


def benchmark_git_environment(ref: str) -> dict[str, str]:
    validate_ref_name(ref)
    return {
        "DISPATCH_REF": ref,
        "GIT_AUTHOR_NAME": "Dispatches Replay",
        "GIT_AUTHOR_EMAIL": "dispatches-replay@invalid.example",
        "GIT_COMMITTER_NAME": "Dispatches Replay",
        "GIT_COMMITTER_EMAIL": "dispatches-replay@invalid.example",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "safe.directory",
        "GIT_CONFIG_VALUE_0": "*",
    }
