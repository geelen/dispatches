from __future__ import annotations

import shutil
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .ledger import export_ledger
from .util import (
    EvaluationError,
    canonical_json,
    read_json,
    require_string,
    safe_relative,
    sha256_file,
    sha256_bytes,
    sha256_text,
    write_json,
)


AUTHORIZED_GENERATOR_INPUTS = ("task", "patch", "validation")
FORBIDDEN_GENERATOR_NAMES = (
    "accepted",
    "discussion",
    "review",
    "supervisor",
    "trace",
    "reference",
)


@dataclass(frozen=True)
class SealedCase:
    root: Path
    manifest: dict[str, Any]

    @property
    def case_id(self) -> str:
        return require_string(self.manifest.get("caseId"), "caseId")

    def artifact(self, name: str) -> Path:
        artifacts = self.manifest.get("artifacts")
        if not isinstance(artifacts, dict) or not isinstance(artifacts.get(name), dict):
            raise EvaluationError(f"Case {self.case_id} has no {name} artifact")
        entry = artifacts[name]
        path = safe_relative(
            self.root, require_string(entry.get("path"), f"artifacts.{name}.path")
        )
        expected = require_string(entry.get("sha256"), f"artifacts.{name}.sha256")
        if not path.is_file() or sha256_file(path) != expected:
            raise EvaluationError(
                f"Case {self.case_id} artifact {name} failed its SHA-256 check"
            )
        return path

    def text(self, name: str) -> str:
        return self.artifact(name).read_text(encoding="utf-8")


def load_case(path: Path) -> SealedCase:
    root = path.resolve()
    manifest = read_json(root / "case.json")
    if not isinstance(manifest, dict) or manifest.get("schemaVersion") != 1:
        raise EvaluationError(f"Unsupported case manifest at {root}")
    sealed = SealedCase(root, manifest)
    for name in (*AUTHORIZED_GENERATOR_INPUTS, "reference", "handoverEvents"):
        sealed.artifact(name)
    return sealed


def _copy_artifact(source: Path, destination: Path) -> dict[str, str]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    return {"path": destination.name, "sha256": sha256_file(destination)}


def _discussion_reference(discussion: Any) -> dict[str, str]:
    if not isinstance(discussion, dict) or not isinstance(
        discussion.get("pullRequest"), dict
    ):
        raise EvaluationError(
            "Bundle discussion does not contain a GitHub pullRequest object"
        )
    pull_request = discussion["pullRequest"]
    title = require_string(pull_request.get("title"), "discussion.pullRequest.title")
    body = pull_request.get("body")
    if body is None:
        body = ""
    if not isinstance(body, str):
        raise EvaluationError("discussion.pullRequest.body must be a string")
    return {"title": title, "body": body}


def _reference_overlap(task: str, body: str) -> tuple[float, bool]:
    task_tokens = re.findall(r"[a-z0-9_]+", task.lower())
    body_tokens = re.findall(r"[a-z0-9_]+", body.lower())
    if not task_tokens or not body_tokens:
        return 0.0, False
    task_set = set(task_tokens)
    body_set = set(body_tokens)
    containment = len(task_set & body_set) / min(len(task_set), len(body_set))
    shared_length = min(len(task_tokens), len(body_tokens))
    # Exact short copies are still leakage; substantial near-copies catch light
    # reformatting while avoiding ordinary overlap in a concise request.
    risky = (shared_length >= 5 and containment == 1.0) or (
        shared_length >= 30 and containment >= 0.85
    )
    return containment, risky


def export_replay_case(
    *,
    bundle_directory: Path,
    run_directory: Path,
    workspace: Path,
    dispatch_ref: str,
    output: Path,
    skill_path: Path,
    allow_unvalidated: bool = False,
) -> SealedCase:
    """Seal the post-replay inputs while excluding every supervisor/oracle artifact."""
    bundle_directory = bundle_directory.resolve()
    run_directory = run_directory.resolve()
    workspace = workspace.resolve()
    metadata = read_json(bundle_directory / "bundle.json")
    metrics = read_json(run_directory / "metrics.json")
    if not isinstance(metadata, dict) or metadata.get("schemaVersion") != 1:
        raise EvaluationError("Unsupported PR Replay bundle")
    if not isinstance(metrics, dict):
        raise EvaluationError("PR Replay metrics must be a JSON object")
    if not allow_unvalidated and not (
        metrics.get("status") == "complete" and metrics.get("validationPassed") is True
    ):
        raise EvaluationError(
            "Only supervisor-complete, independently validated replays may be evaluated"
        )

    files = metadata.get("files")
    if not isinstance(files, dict):
        raise EvaluationError("Bundle files block is missing")
    prompt_path = safe_relative(
        bundle_directory,
        require_string(files.get("initialPrompt"), "files.initialPrompt"),
    )
    discussion_path = safe_relative(
        bundle_directory, require_string(files.get("reviews"), "files.reviews")
    )
    final_patch = (run_directory / "final.patch").resolve()
    accepted_patch = safe_relative(
        bundle_directory,
        require_string(files.get("acceptedPatch"), "files.acceptedPatch"),
    )
    if final_patch == accepted_patch or not final_patch.is_file():
        raise EvaluationError(
            "A replay-produced final.patch is required; the accepted reference patch is forbidden"
        )
    case_id = require_string(metadata.get("id"), "bundle.id")
    if metrics.get("caseId") != case_id:
        raise EvaluationError("PR Replay metrics caseId does not match the bundle")
    snapshot = metadata.get("snapshot") or {}
    base_commit = require_string(snapshot.get("baseCommit"), "snapshot.baseCommit")
    head = subprocess.run(
        ["git", "-C", str(workspace), "rev-parse", "HEAD"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if head.returncode != 0 or head.stdout.strip() != base_commit:
        raise EvaluationError(
            "Retained workspace HEAD does not match the bundle base commit"
        )
    reproduced_patch = subprocess.run(
        ["git", "-C", str(workspace), "diff", "--binary", "HEAD"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if reproduced_patch.returncode != 0 or sha256_bytes(
        reproduced_patch.stdout
    ) != sha256_file(final_patch):
        raise EvaluationError(
            "Replay final.patch does not match the retained workspace diff"
        )

    output = output.resolve()
    if output.exists() and any(output.iterdir()):
        raise EvaluationError(f"Output directory is not empty: {output}")
    output.mkdir(parents=True, exist_ok=True)
    artifacts: dict[str, dict[str, str]] = {}
    artifacts["task"] = _copy_artifact(prompt_path, output / "task.md")
    artifacts["patch"] = _copy_artifact(final_patch, output / "final.patch")

    validation = {
        "status": metrics.get("status"),
        "validationPassed": metrics.get("validationPassed"),
        "validationMs": metrics.get("validationMs"),
        "commands": (metadata.get("validation") or {}).get("commands", []),
        "successContract": (metadata.get("validation") or {}).get(
            "successContract", ""
        ),
    }
    validation_path = output / "validation.json"
    write_json(validation_path, validation)
    artifacts["validation"] = {
        "path": validation_path.name,
        "sha256": sha256_file(validation_path),
    }

    reference = _discussion_reference(read_json(discussion_path))
    reference_path = output / "reference.json"
    write_json(reference_path, reference)
    artifacts["reference"] = {
        "path": reference_path.name,
        "sha256": sha256_file(reference_path),
    }

    ledger_manifest = export_ledger(
        workspace, dispatch_ref, output / "handover", skill_path=skill_path
    )
    events_path = output / "handover" / "events.jsonl"
    artifacts["handoverEvents"] = {
        "path": str(events_path.relative_to(output)),
        "sha256": sha256_file(events_path),
    }

    source = metadata.get("pullRequest") or {}
    common_input_digest = sha256_text(
        canonical_json(
            {name: artifacts[name]["sha256"] for name in AUTHORIZED_GENERATOR_INPUTS}
        )
    )
    task_text = prompt_path.read_text(encoding="utf-8")
    reference_overlap, reference_risk = _reference_overlap(
        task_text,
        f"{reference['title']}\n{reference['body']}",
    )
    reference_patch_equivalent = sha256_file(final_patch) == sha256_file(accepted_patch)
    manifest = {
        "schemaVersion": 1,
        "caseId": case_id,
        "source": {
            "url": source.get("url"),
            "number": source.get("number"),
            "mergedAt": source.get("mergedAt"),
            "baseCommit": snapshot.get("baseCommit"),
            "targetCommit": snapshot.get("targetCommit"),
        },
        "replay": {
            "adapter": metrics.get("adapter"),
            "model": metrics.get("model"),
            "trial": metrics.get("trial"),
            "status": metrics.get("status"),
            "validationPassed": metrics.get("validationPassed"),
        },
        "artifacts": artifacts,
        "handover": ledger_manifest,
        "commonInputSha256": common_input_digest,
        "integrity": {
            "generatorInputs": list(AUTHORIZED_GENERATOR_INPUTS),
            "forbiddenInputs": list(FORBIDDEN_GENERATOR_NAMES),
            "oracleArtifactsInGeneratorInputs": False,
            "referenceTaskTokenContainment": round(reference_overlap, 4),
            "referenceTaskLeakageRisk": reference_risk,
            "referencePatchEquivalentToReplay": reference_patch_equivalent,
        },
    }
    write_json(output / "case.json", manifest)
    return load_case(output)
