from __future__ import annotations

import hashlib
import json
import os
import signal
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .artifacts import SealedCase, export_replay_case, load_case
from .ledger import benchmark_git_environment, validate_ref_name
from .util import (
    EvaluationError,
    read_json,
    sha256_file,
    sha256_text,
    sha256_tree,
    write_json,
)


@dataclass(frozen=True)
class ReplayProfile:
    worker_model: str
    supervisor_model: str
    worker_effort: str = "xhigh"
    supervisor_effort: str = "xhigh"
    max_turns: int = 8
    trial: int = 1


def _copy_profiled_bundle(
    *,
    bundle: Path,
    destination: Path,
    skill_path: Path,
    references: Path,
    dispatch_ref: str,
) -> Path:
    """Create an ignored bundle with a readable project mirror of the worker skill."""
    shutil.copytree(bundle.resolve(), destination)
    profile = destination / ".agent-profile"
    profile.mkdir()
    shutil.copyfile(skill_path, profile / "SKILL.md")
    shutil.copytree(references, profile / "references")
    metadata_path = destination / "bundle.json"
    metadata = read_json(metadata_path)
    if not isinstance(metadata, dict) or not isinstance(metadata.get("setup"), dict):
        raise EvaluationError("PR Replay bundle has no setup object")
    setup = metadata["setup"]
    public_inputs = list(setup.get("publicInputs") or [])
    profile_files = [
        (profile / "SKILL.md", "input-0.md"),
        (profile / "references" / "protocol.md", "input-1.md"),
        (profile / "references" / "evaluation.md", "input-2.md"),
        (profile / "references" / "reviewer.md", "input-3.md"),
    ]
    for source, input_name in profile_files:
        public_inputs.append(
            {
                "source": str(source.relative_to(destination)),
                "destination": f".pr-replay-inputs/profile/{input_name}",
                "sha256": sha256_file(source),
                "description": "Pinned offline repository prerequisite.",
                "provenance": {
                    "url": "https://example.invalid/pinned-offline-input",
                    "revision": sha256_file(source),
                },
            }
        )
    setup["publicInputs"] = public_inputs
    install = " && ".join(
        (
            "mkdir -p .agents/skills/dispatches/references",
            "cp .pr-replay-inputs/profile/input-0.md .agents/skills/dispatches/SKILL.md",
            "cp .pr-replay-inputs/profile/input-1.md .agents/skills/dispatches/references/protocol.md",
            "cp .pr-replay-inputs/profile/input-2.md .agents/skills/dispatches/references/evaluation.md",
            "cp .pr-replay-inputs/profile/input-3.md .agents/skills/dispatches/references/reviewer.md",
            "printf '\\n/.agents/skills/dispatches/\\n' >> .git/info/exclude",
        )
    )
    setup["commands"] = [
        {"run": install, "timeoutSeconds": 30},
        *list(setup.get("commands") or []),
    ]
    setup["environment"] = {
        **dict(setup.get("environment") or {}),
        **benchmark_git_environment(dispatch_ref),
    }
    write_json(metadata_path, metadata)
    return destination


def _create_worker_skill(
    *, destination: Path, skill_path: Path, references: Path
) -> Path:
    """Build the exact standalone skill directory consumed by PR Replay."""
    skill = destination / "dispatches"
    skill.mkdir(parents=True)
    shutil.copyfile(skill_path, skill / "SKILL.md")
    shutil.copytree(references, skill / "references")
    return skill


def _worker_skill_digest(skill: Path) -> tuple[str, int]:
    """Match PR Replay's deterministic worker-skill attestation algorithm."""
    directories: list[str] = []
    files: list[tuple[str, bytes, int]] = []

    def visit(directory: Path) -> None:
        for path in sorted(
            directory.iterdir(), key=lambda item: (item.name.casefold(), item.name)
        ):
            relative = path.relative_to(skill).as_posix()
            if path.is_symlink():
                raise EvaluationError(f"Worker skill may not contain symlinks: {path}")
            if path.is_dir():
                directories.append(relative)
                visit(path)
            elif path.is_file():
                files.append((relative, path.read_bytes(), path.stat().st_mode & 0o777))
            else:
                raise EvaluationError(f"Worker skill has a special file: {path}")

    visit(skill)
    digest = hashlib.sha256()
    for relative in directories:
        digest.update(f"directory\0{relative}\0".encode())
    for relative, contents, mode in files:
        digest.update(f"file\0{relative}\0{mode:o}\0{len(contents)}\0".encode())
        digest.update(contents)
        digest.update(b"\0")
    return digest.hexdigest(), len(files)


def _require_worker_skill_attestation(
    *, run_directory: Path, expected_sha256: str, expected_files: int
) -> None:
    trace = run_directory / "trace.jsonl"
    if not trace.is_file():
        raise EvaluationError("PR Replay worker trace is unavailable")
    matches: list[dict[str, Any]] = []
    for line in trace.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError as error:
            raise EvaluationError("PR Replay trace contains invalid JSON") from error
        if isinstance(event, dict) and event.get("type") == "worker.skills.installed":
            data = event.get("data")
            skills = data.get("skills") if isinstance(data, dict) else None
            if isinstance(skills, list):
                matches.extend(item for item in skills if isinstance(item, dict))
    expected = {
        "name": "dispatches",
        "sha256": expected_sha256,
        "fileCount": expected_files,
    }
    if matches != [expected]:
        raise EvaluationError(
            f"PR Replay worker-skill attestation changed: {matches!r}"
        )


def _require_dispatch_export(
    *, run_directory: Path, dispatch_ref: str, expected_head: str
) -> dict[str, str]:
    artifact_directory = run_directory / "artifacts"
    manifest_path = artifact_directory / "dispatch-refs-v1.json"
    bundle_path = artifact_directory / "dispatch-refs-v1.bundle"
    manifest = read_json(manifest_path)
    expected_refs = [{"ref": dispatch_ref, "commit": expected_head}]
    if (
        not isinstance(manifest, dict)
        or manifest.get("schemaVersion") != 1
        or manifest.get("namespace") != "refs/dispatches/v1/session/"
        or manifest.get("refs") != expected_refs
    ):
        raise EvaluationError(
            "PR Replay dispatch-ref manifest does not match the ledger"
        )
    bundle = manifest.get("bundle")
    if (
        not isinstance(bundle, dict)
        or bundle.get("file") != bundle_path.name
        or bundle.get("sha256") != sha256_file(bundle_path)
    ):
        raise EvaluationError("PR Replay dispatch-ref bundle identity is invalid")
    heads = subprocess.run(
        ["git", "bundle", "list-heads", str(bundle_path)],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if (
        heads.returncode != 0
        or heads.stdout.strip() != f"{expected_head} {dispatch_ref}"
    ):
        raise EvaluationError("PR Replay dispatch-ref bundle head is invalid")
    return {
        "dispatchExportManifestSha256": sha256_file(manifest_path),
        "dispatchExportBundleSha256": sha256_file(bundle_path),
    }


def _find_single_metrics(output: Path) -> Path:
    matches = list(output.rglob("metrics.json"))
    if len(matches) != 1:
        raise EvaluationError(
            f"Expected one PR Replay metrics.json under {output}, found {len(matches)}"
        )
    return matches[0]


def _git_head(repository: Path) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(repository), "rev-parse", "HEAD"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def _git_status(repository: Path) -> str:
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repository),
            "status",
            "--porcelain=v1",
            "--untracked-files=all",
        ],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0:
        raise EvaluationError(
            f"Cannot inspect PR Replay source state: {result.stderr.strip()}"
        )
    return result.stdout


def _image_identity(image: str) -> str:
    result = subprocess.run(
        ["docker", "image", "inspect", image, "--format", "{{.Id}}"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0:
        raise EvaluationError(
            result.stderr.strip() or f"Cannot inspect worker image {image}"
        )
    return result.stdout.strip()


def replay_source_identity(
    *,
    pr_replay_root: Path,
    bundle: Path,
    skill_path: Path,
    references: Path,
    worker_instruction_suffix: Path,
    dispatch_ref: str,
    profile: ReplayProfile,
    worker_container_image: str,
) -> dict[str, Any]:
    """Return every mutable source identity that can affect a replay."""
    validate_ref_name(dispatch_ref)
    pr_replay_root = pr_replay_root.resolve()
    status = _git_status(pr_replay_root)
    return {
        "skillSha256": sha256_file(skill_path),
        "referencesTreeSha256": sha256_tree(references),
        "workerInstructionSuffixSha256": sha256_file(worker_instruction_suffix),
        "sourceBundleTreeSha256": sha256_tree(bundle),
        "prReplayCommit": _git_head(pr_replay_root),
        "prReplayStatusSha256": sha256_text(status),
        "prReplayDirty": bool(status),
        "handoverRef": dispatch_ref,
        "workerModel": profile.worker_model,
        "supervisorModel": profile.supervisor_model,
        "workerEffort": profile.worker_effort,
        "supervisorEffort": profile.supervisor_effort,
        "maxTurns": profile.max_turns,
        "trial": profile.trial,
        "workerContainerImage": worker_container_image,
        "workerContainerImageId": _image_identity(worker_container_image),
    }


def _require_worker_suffix_interface(pr_replay_root: Path) -> None:
    cli_source = pr_replay_root / "src" / "cli.ts"
    source = cli_source.read_text(encoding="utf-8") if cli_source.is_file() else ""
    required = (
        "--worker-instruction-suffix-file",
        "--worker-skill",
        "--export-dispatch-refs",
    )
    missing = [option for option in required if option not in source]
    if missing:
        raise EvaluationError(
            f"PR Replay lacks required instrumentation interfaces: {', '.join(missing)}"
        )


def validate_replay_profile(
    *,
    output: Path,
    pr_replay_root: Path,
    bundle: Path,
    skill_path: Path,
    references: Path,
    worker_instruction_suffix: Path,
    dispatch_ref: str,
    profile: ReplayProfile,
    worker_container_image: str,
) -> dict[str, Any]:
    """Reject a retained replay when any external or configured input changed."""
    output = output.resolve()
    value = read_json(output / "profile.json")
    if not isinstance(value, dict):
        raise EvaluationError(f"Invalid replay profile at {output}")
    case_manifest = read_json(output / "case" / "case.json")
    if (
        not isinstance(case_manifest, dict)
        or case_manifest.get("replayProfileSha256")
        != sha256_file(output / "profile.json")
        or case_manifest.get("replayProfile") != value
    ):
        raise EvaluationError("Sealed case does not bind the retained replay profile")
    expected = replay_source_identity(
        pr_replay_root=pr_replay_root,
        bundle=bundle,
        skill_path=skill_path,
        references=references,
        worker_instruction_suffix=worker_instruction_suffix,
        dispatch_ref=dispatch_ref,
        profile=profile,
        worker_container_image=worker_container_image,
    )
    retained_skill = output / "worker-skill" / "dispatches"
    if expected["skillSha256"] != sha256_file(retained_skill / "SKILL.md"):
        raise EvaluationError("Replay identity changed at: skillSha256")
    if expected["referencesTreeSha256"] != sha256_tree(retained_skill / "references"):
        raise EvaluationError("Replay identity changed at: referencesTreeSha256")
    worker_skill_sha256, worker_skill_files = _worker_skill_digest(retained_skill)
    metrics_path = _find_single_metrics(output / "replay")
    metrics = read_json(metrics_path)
    if not isinstance(metrics, dict):
        raise EvaluationError("PR Replay metrics are invalid")
    if metrics.get("completionSemantics") != "validation-gated-v2":
        raise EvaluationError(
            "PR Replay completion semantics are not validation-gated-v2"
        )
    _require_worker_skill_attestation(
        run_directory=metrics_path.parent,
        expected_sha256=worker_skill_sha256,
        expected_files=worker_skill_files,
    )
    handover = case_manifest.get("handover")
    ledger_head = handover.get("head") if isinstance(handover, dict) else None
    if not isinstance(ledger_head, str):
        raise EvaluationError("Sealed case has no ledger head")
    dispatch_identity = _require_dispatch_export(
        run_directory=metrics_path.parent,
        dispatch_ref=dispatch_ref,
        expected_head=ledger_head,
    )
    expected.update(
        {
            "profiledBundleTreeSha256": sha256_tree(output / "profiled-bundle"),
            "workerSkillSha256": worker_skill_sha256,
            "workerSkillFileCount": worker_skill_files,
            "completionSemantics": "validation-gated-v2",
            **dispatch_identity,
        }
    )
    mismatches = [
        key
        for key, expected_value in expected.items()
        if value.get(key) != expected_value
    ]
    if mismatches:
        raise EvaluationError(f"Replay identity changed at: {', '.join(mismatches)}")
    return value


def _write_replay_staging_identity(
    *,
    output: Path,
    source_identity: dict[str, Any],
    profiled_bundle: Path,
    worker_skill: Path,
) -> None:
    worker_skill_sha256, worker_skill_files = _worker_skill_digest(worker_skill)
    write_json(
        output / "staging.identity.json",
        {
            "schemaVersion": 1,
            "sourceIdentity": source_identity,
            "profiledBundleTreeSha256": sha256_tree(profiled_bundle),
            "workerSkillSha256": worker_skill_sha256,
            "workerSkillFileCount": worker_skill_files,
        },
    )


def _find_replay_staging(
    *, final_output: Path, source_identity: dict[str, Any]
) -> Path | None:
    candidates = sorted(final_output.parent.glob(f".{final_output.name}.tmp-*"))
    if not candidates:
        return None
    if len(candidates) != 1:
        raise EvaluationError(
            f"Multiple replay staging outputs exist for {final_output}: "
            + ", ".join(path.name for path in candidates)
        )
    output = candidates[0]
    identity = read_json(output / "staging.identity.json")
    profiled_bundle = output / "profiled-bundle"
    worker_skill = output / "worker-skill" / "dispatches"
    if (
        not isinstance(identity, dict)
        or identity.get("schemaVersion") != 1
        or identity.get("sourceIdentity") != source_identity
        or not profiled_bundle.is_dir()
        or not worker_skill.is_dir()
    ):
        raise EvaluationError(
            f"Replay staging output cannot be resumed safely: {output}"
        )
    worker_skill_sha256, worker_skill_files = _worker_skill_digest(worker_skill)
    if (
        identity.get("profiledBundleTreeSha256") != sha256_tree(profiled_bundle)
        or identity.get("workerSkillSha256") != worker_skill_sha256
        or identity.get("workerSkillFileCount") != worker_skill_files
    ):
        raise EvaluationError(f"Replay staging identity changed: {output}")
    return output


def _seal_completed_replay(
    *,
    output: Path,
    final_output: Path,
    source_identity: dict[str, Any],
    skill_path: Path,
    worker_instruction_suffix: Path,
    dispatch_ref: str,
    pr_replay_exit_code: int | None,
    resumed_from_staging: bool,
) -> SealedCase:
    profiled_bundle = output / "profiled-bundle"
    worker_skill = output / "worker-skill" / "dispatches"
    worker_skill_sha256, worker_skill_files = _worker_skill_digest(worker_skill)
    metrics_path = _find_single_metrics(output / "replay")
    metrics = read_json(metrics_path)
    if not isinstance(metrics, dict):
        raise EvaluationError("PR Replay metrics are invalid")
    if metrics.get("completionSemantics") != "validation-gated-v2":
        raise EvaluationError("PR Replay did not use validation-gated-v2 completion")
    if (
        metrics.get("status") != "complete"
        or metrics.get("validationPassed") is not True
    ):
        raise EvaluationError(
            "PR Replay staging is not complete with passing validation"
        )
    suffix_digest = sha256_file(worker_instruction_suffix)
    if metrics.get("workerInstructionSuffixSha256") != suffix_digest:
        raise EvaluationError(
            "PR Replay did not attest the exact worker instruction suffix"
        )
    workspace_value = metrics.get("workspacePath")
    if not isinstance(workspace_value, str):
        raise EvaluationError("PR Replay did not retain workspacePath")
    workspace = Path(workspace_value).resolve()
    if not workspace.is_dir():
        raise EvaluationError(
            f"PR Replay workspace was removed before collection: {workspace}"
        )
    _require_worker_skill_attestation(
        run_directory=metrics_path.parent,
        expected_sha256=worker_skill_sha256,
        expected_files=worker_skill_files,
    )
    ledger_head = subprocess.run(
        ["git", "-C", str(workspace), "rev-parse", dispatch_ref],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if ledger_head.returncode != 0:
        raise EvaluationError("PR Replay worker did not create the required ledger ref")
    dispatch_identity = _require_dispatch_export(
        run_directory=metrics_path.parent,
        dispatch_ref=dispatch_ref,
        expected_head=ledger_head.stdout.strip(),
    )

    profile_manifest: dict[str, Any] = {
        "schemaVersion": 1,
        **source_identity,
        "profiledBundleTreeSha256": sha256_tree(profiled_bundle),
        "profiledBundleSha256": sha256_file(profiled_bundle / "bundle.json"),
        "workerSkillSha256": worker_skill_sha256,
        "workerSkillFileCount": worker_skill_files,
        "completionSemantics": "validation-gated-v2",
        **dispatch_identity,
        "prReplayExitCode": pr_replay_exit_code,
        "resumedFromCompletedStaging": resumed_from_staging,
        "codexHomeIsolatedByPrReplay": True,
        "skillInstalledByPrReplay": True,
        "skillMirroredAsProjectInput": True,
    }
    write_json(output / "profile.json", profile_manifest)
    export_replay_case(
        bundle_directory=profiled_bundle,
        run_directory=metrics_path.parent,
        workspace=workspace,
        dispatch_ref=dispatch_ref,
        output=output / "case",
        skill_path=skill_path,
    )
    case_manifest_path = output / "case" / "case.json"
    case_manifest = read_json(case_manifest_path)
    if not isinstance(case_manifest, dict):
        raise EvaluationError("Exported case manifest is invalid")
    case_manifest["replayProfileSha256"] = sha256_file(output / "profile.json")
    case_manifest["replayProfile"] = profile_manifest
    write_json(case_manifest_path, case_manifest)
    output.replace(final_output)
    return load_case(final_output / "case")


def run_replay_and_export(
    *,
    pr_replay_root: Path,
    bundle: Path,
    output: Path,
    prepared_root: Path,
    skill_path: Path,
    references: Path,
    worker_instruction_suffix: Path,
    dispatch_ref: str,
    profile: ReplayProfile,
    bun_executable: str | None = None,
    worker_container_image: str = "pr-replay-runtime:latest",
    timeout_seconds: int = 14_400,
) -> SealedCase:
    """Run one retained PR Replay trial with an exact project skill, then seal its ledger."""
    _require_worker_suffix_interface(pr_replay_root.resolve())
    source_identity = replay_source_identity(
        pr_replay_root=pr_replay_root,
        bundle=bundle.resolve(),
        skill_path=skill_path.resolve(),
        references=references.resolve(),
        worker_instruction_suffix=worker_instruction_suffix.resolve(),
        dispatch_ref=dispatch_ref,
        profile=profile,
        worker_container_image=worker_container_image,
    )
    if source_identity["prReplayDirty"]:
        raise EvaluationError(
            "PR Replay source tree is dirty; commit or remove changes before a reproducible run"
        )
    final_output = output.resolve()
    if final_output.exists():
        raise EvaluationError(f"Replay output already exists: {final_output}")
    final_output.parent.mkdir(parents=True, exist_ok=True)
    retained_staging = _find_replay_staging(
        final_output=final_output, source_identity=source_identity
    )
    if retained_staging is not None:
        return _seal_completed_replay(
            output=retained_staging,
            final_output=final_output,
            source_identity=source_identity,
            skill_path=skill_path,
            worker_instruction_suffix=worker_instruction_suffix,
            dispatch_ref=dispatch_ref,
            pr_replay_exit_code=None,
            resumed_from_staging=True,
        )
    output = final_output.with_name(f".{final_output.name}.tmp-{os.getpid()}")
    if output.exists():
        raise EvaluationError(f"Replay staging output already exists: {output}")
    output.mkdir()
    profiled_bundle = _copy_profiled_bundle(
        bundle=bundle,
        destination=output / "profiled-bundle",
        skill_path=skill_path.resolve(),
        references=references.resolve(),
        dispatch_ref=dispatch_ref,
    )
    worker_skill = _create_worker_skill(
        destination=output / "worker-skill",
        skill_path=skill_path.resolve(),
        references=references.resolve(),
    )
    _write_replay_staging_identity(
        output=output,
        source_identity=source_identity,
        profiled_bundle=profiled_bundle,
        worker_skill=worker_skill,
    )
    skill_digest = source_identity["skillSha256"]
    raw_output = output / "replay"
    resolved_bun = (
        bun_executable
        or shutil.which("bun")
        or str(pr_replay_root / "node_modules" / ".bin" / "bun")
    )
    if not Path(resolved_bun).is_file() and shutil.which(resolved_bun) is None:
        raise EvaluationError(
            "Bun is unavailable on PATH and PR Replay has no local node_modules/.bin/bun"
        )
    command = [
        resolved_bun,
        "run",
        str((pr_replay_root / "src" / "cli.ts").resolve()),
        "run",
        "--bundle",
        str(profiled_bundle),
        "--model",
        profile.worker_model,
        "--supervisor-model",
        profile.supervisor_model,
        "--worker-effort",
        profile.worker_effort,
        "--supervisor-effort",
        profile.supervisor_effort,
        "--service-tier",
        "none",
        "--supervisor-service-tier",
        "none",
        "--mode",
        "auto",
        "--trial",
        str(profile.trial),
        "--max-turns",
        str(profile.max_turns),
        "--prepared-root",
        str((prepared_root / skill_digest[:16]).resolve()),
        "--output",
        str(raw_output),
        "--backend",
        "docker",
        "--container-image",
        worker_container_image,
        "--headless",
        "--worker-skill",
        str(worker_skill),
        "--export-dispatch-refs",
        "--worker-instruction-suffix-file",
        str(worker_instruction_suffix.resolve()),
        "--quiet",
    ]
    stdout_path = output / "replay.stdout.log"
    stderr_path = output / "replay.stderr.log"
    with (
        stdout_path.open("w", encoding="utf-8") as stdout,
        stderr_path.open("w", encoding="utf-8") as stderr,
    ):
        process = subprocess.Popen(
            command,
            cwd=pr_replay_root,
            env={**os.environ, **benchmark_git_environment(dispatch_ref)},
            text=True,
            stdout=stdout,
            stderr=stderr,
            start_new_session=True,
        )
        try:
            return_code = process.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired as error:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            raise EvaluationError(
                f"PR Replay timed out after {timeout_seconds} seconds"
            ) from error
    if return_code != 0:
        raise EvaluationError(
            f"PR Replay exited with {return_code}; inspect {stdout_path.name} and {stderr_path.name} in {output}"
        )
    return _seal_completed_replay(
        output=output,
        final_output=final_output,
        source_identity=source_identity,
        skill_path=skill_path,
        worker_instruction_suffix=worker_instruction_suffix,
        dispatch_ref=dispatch_ref,
        pr_replay_exit_code=return_code,
        resumed_from_staging=False,
    )
