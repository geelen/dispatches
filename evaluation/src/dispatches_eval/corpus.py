from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from .util import (
    EvaluationError,
    canonical_json,
    read_json,
    sha256_file,
    sha256_text,
    sha256_tree,
    write_json,
)


REQUIRED_RECIPE_FIELDS = (
    "id",
    "repository",
    "pullRequest",
    "targetCommit",
    "evidenceCutoff",
    "prompt",
    "supervisor",
    "setupCommands",
    "validationCommands",
    "successContract",
    "setupNotes",
)


def load_capture_recipes(path: Path) -> list[dict[str, Any]]:
    value = read_json(path)
    if not isinstance(value, dict) or value.get("schemaVersion") != 1:
        raise EvaluationError("Capture recipes must be a schemaVersion 1 object")
    cases = value.get("cases")
    if not isinstance(cases, list) or not cases:
        raise EvaluationError("Capture recipes must contain cases")
    seen: set[str] = set()
    for case in cases:
        if not isinstance(case, dict):
            raise EvaluationError("Every capture recipe must be an object")
        missing = [field for field in REQUIRED_RECIPE_FIELDS if field not in case]
        if missing:
            raise EvaluationError(f"Capture recipe is missing: {', '.join(missing)}")
        case_id = case["id"]
        if not isinstance(case_id, str) or not case_id or case_id in seen:
            raise EvaluationError(
                f"Capture recipe id is empty or duplicated: {case_id!r}"
            )
        if not isinstance(case["pullRequest"], int) or case["pullRequest"] < 1:
            raise EvaluationError(
                f"Capture recipe {case_id} has an invalid pull request"
            )
        for field in ("setupCommands", "validationCommands"):
            commands = case[field]
            if (
                not isinstance(commands, list)
                or not commands
                or not all(isinstance(command, str) and command for command in commands)
            ):
                raise EvaluationError(
                    f"Capture recipe {case_id} needs non-empty {field}"
                )
        seen.add(case_id)
    return cases


def _bun_executable(pr_replay_root: Path) -> str:
    executable = shutil.which("bun")
    local = pr_replay_root / "node_modules" / ".bin" / "bun"
    if executable:
        return executable
    if local.is_file():
        return str(local)
    raise EvaluationError("Bun is unavailable for PR Replay capture")


def _validate_existing_bundle(*, cli: Path, bun: str, bundle: Path) -> None:
    result = subprocess.run(
        [bun, "run", str(cli), "validate", "--bundle", str(bundle)],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=300,
    )
    if result.returncode != 0:
        raise EvaluationError(
            f"Captured bundle {bundle.name} failed validation: {result.stderr.strip()}"
        )


def _revalidation_runner_identity(
    pr_replay_root: Path, container_image: str
) -> dict[str, str]:
    def command(*arguments: str) -> str:
        result = subprocess.run(
            list(arguments),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=30,
        )
        if result.returncode != 0:
            raise EvaluationError(
                result.stderr.strip()
                or f"Cannot inspect revalidation identity: {' '.join(arguments)}"
            )
        return result.stdout.strip()

    status = command(
        "git",
        "-C",
        str(pr_replay_root),
        "status",
        "--porcelain=v1",
        "--untracked-files=all",
    )
    if status:
        raise EvaluationError(
            "PR Replay source tree is dirty; revalidation requires an exact committed runner"
        )
    return {
        "prReplayCommit": command(
            "git", "-C", str(pr_replay_root), "rev-parse", "HEAD"
        ),
        "prReplayStatusSha256": sha256_text(status),
        "containerImage": container_image,
        "containerImageId": command(
            "docker", "image", "inspect", container_image, "--format", "{{.Id}}"
        ),
    }


def _revalidation_case_identity(
    *,
    entry: dict[str, Any],
    capture_manifest_sha256: str,
    runner_identity: dict[str, str],
) -> dict[str, Any]:
    case_id = str(entry.get("id", ""))
    bundle = Path(str(entry.get("bundle", ""))).resolve()
    bundle_json = bundle / "bundle.json"
    accepted_patch = bundle / "accepted.patch"
    if not case_id or not bundle_json.is_file() or not accepted_patch.is_file():
        raise EvaluationError(f"Capture entry {case_id!r} has incomplete bundle inputs")
    current_json_sha = sha256_file(bundle_json)
    current_tree_sha = sha256_tree(bundle)
    if entry.get("bundleJsonSha256") != current_json_sha:
        raise EvaluationError(f"Captured bundle JSON changed for {case_id}")
    if entry.get("bundleTreeSha256") != current_tree_sha:
        raise EvaluationError(f"Captured bundle tree changed for {case_id}")
    return {
        "schemaVersion": 1,
        "caseId": case_id,
        "captureManifestSha256": capture_manifest_sha256,
        "captureEntrySha256": sha256_text(canonical_json(entry)),
        "bundleJsonSha256": current_json_sha,
        "bundleTreeSha256": current_tree_sha,
        "acceptedPatchSha256": sha256_file(accepted_patch),
        **runner_identity,
    }


def capture_public_corpus(
    *,
    recipe_path: Path,
    pr_replay_root: Path,
    output: Path,
) -> dict[str, Any]:
    """Capture or resume exact public bundles from tracked, oracle-separated recipes."""
    recipe_path = recipe_path.resolve()
    pr_replay_root = pr_replay_root.resolve()
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    snapshot = output / "recipes.snapshot.json"
    recipe_value = read_json(recipe_path)
    if snapshot.is_file() and read_json(snapshot) != recipe_value:
        raise EvaluationError(
            "Capture recipes changed after this corpus run was created"
        )
    if not snapshot.is_file():
        write_json(snapshot, recipe_value)
    recipes = load_capture_recipes(recipe_path)
    cli = pr_replay_root / "src" / "cli.ts"
    if not cli.is_file():
        raise EvaluationError(f"PR Replay CLI is missing at {cli}")
    bun = _bun_executable(pr_replay_root)
    captured: list[dict[str, Any]] = []
    for recipe in recipes:
        case_id = recipe["id"]
        bundle = output / case_id
        if not (bundle / "bundle.json").is_file():
            if bundle.exists():
                raise EvaluationError(
                    f"Incomplete capture directory already exists: {bundle}"
                )
            with tempfile.TemporaryDirectory(
                prefix=f"handover-capture-{case_id}-"
            ) as directory:
                temporary = Path(directory)
                prompt = temporary / "prompt.md"
                supervisor = temporary / "supervisor.md"
                prompt.write_text(
                    str(recipe["prompt"]).rstrip() + "\n", encoding="utf-8"
                )
                supervisor.write_text(
                    str(recipe["supervisor"]).rstrip() + "\n", encoding="utf-8"
                )
                command = [
                    bun,
                    "run",
                    str(cli),
                    "capture",
                    "github",
                    "--repo",
                    str(recipe["repository"]),
                    "--clone-url",
                    f"https://github.com/{recipe['repository']}.git",
                    "--pr",
                    str(recipe["pullRequest"]),
                    "--output",
                    str(bundle),
                    "--target-commit",
                    str(recipe["targetCommit"]),
                    "--evidence-cutoff",
                    str(recipe["evidenceCutoff"]),
                    "--exclude-bots",
                    "--prompt-file",
                    str(prompt),
                    "--prompt-confidence",
                    "medium",
                    "--supervisor-file",
                    str(supervisor),
                    "--success-contract",
                    str(recipe["successContract"]),
                    "--setup-notes",
                    str(recipe["setupNotes"]),
                ]
                for setup in recipe["setupCommands"]:
                    command.extend(("--setup-command", setup))
                for validation in recipe["validationCommands"]:
                    command.extend(("--validation-command", validation))
                for name, value in dict(recipe.get("setupEnvironment") or {}).items():
                    command.extend(("--setup-env", f"{name}={value}"))
                for attempt in range(5):
                    result = subprocess.run(
                        command,
                        cwd=pr_replay_root,
                        text=True,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        check=False,
                        timeout=1800,
                    )
                    if result.returncode == 0:
                        break
                    detail = result.stderr.strip() or result.stdout[-4000:].strip()
                    transient = any(
                        marker in detail.lower()
                        for marker in (
                            "tls handshake timeout",
                            "connection reset",
                            "connection timed out",
                            "temporary failure",
                            "http 502",
                            "http 503",
                        )
                    )
                    if not transient or attempt == 4:
                        raise EvaluationError(f"Capture failed for {case_id}: {detail}")
                    time.sleep(2 ** (attempt + 1))
        _validate_existing_bundle(cli=cli, bun=bun, bundle=bundle)
        metadata = read_json(bundle / "bundle.json")
        if not isinstance(metadata, dict) or metadata.get("id") != case_id:
            raise EvaluationError(f"Captured bundle identity does not match {case_id}")
        captured.append(
            {
                "id": case_id,
                "bundle": str(bundle),
                "bundleJsonSha256": sha256_file(bundle / "bundle.json"),
                "bundleTreeSha256": sha256_tree(bundle),
            }
        )
        write_json(
            output / "capture.json",
            {
                "schemaVersion": 1,
                "recipeSha256": sha256_file(recipe_path),
                "cases": captured,
            },
        )
    return read_json(output / "capture.json")


def revalidate_public_corpus(
    *,
    capture_manifest: Path,
    pr_replay_root: Path,
    prepared_root: Path,
    output: Path,
    container_image: str,
    concurrency: int = 2,
) -> dict[str, Any]:
    """Apply every accepted patch and run its network-isolated contract."""
    if concurrency < 1:
        raise EvaluationError("Revalidation concurrency must be positive")
    manifest = read_json(capture_manifest)
    cases = manifest.get("cases") if isinstance(manifest, dict) else None
    if not isinstance(cases, list) or not cases:
        raise EvaluationError("Capture manifest has no cases")
    pr_replay_root = pr_replay_root.resolve()
    prepared_root = prepared_root.resolve()
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    cli = pr_replay_root / "src" / "cli.ts"
    bun = _bun_executable(pr_replay_root)
    capture_manifest_sha256 = sha256_file(capture_manifest)
    runner_identity = _revalidation_runner_identity(pr_replay_root, container_image)

    def validate_case(entry: dict[str, Any]) -> dict[str, Any]:
        case_id = str(entry.get("id", ""))
        bundle = Path(str(entry.get("bundle", ""))).resolve()
        result_path = output / case_id / "revalidation.json"
        identity_path = output / case_id / "identity.json"
        expected_identity = _revalidation_case_identity(
            entry=entry,
            capture_manifest_sha256=capture_manifest_sha256,
            runner_identity=runner_identity,
        )
        if result_path.is_file():
            if not identity_path.is_file():
                raise EvaluationError(
                    f"Retained revalidation for {case_id} has no identity sidecar"
                )
            retained_identity = read_json(identity_path)
            expected_with_result = {
                **expected_identity,
                "resultSha256": sha256_file(result_path),
            }
            if not isinstance(retained_identity, dict) or any(
                retained_identity.get(key) != value
                for key, value in expected_with_result.items()
            ):
                raise EvaluationError(
                    f"Retained revalidation identity changed for {case_id}"
                )
        elif identity_path.exists():
            raise EvaluationError(
                f"Incomplete retained revalidation identity for {case_id}"
            )
        if not result_path.is_file():
            result = subprocess.run(
                [
                    bun,
                    "run",
                    str(cli),
                    "revalidate",
                    "--bundle",
                    str(bundle),
                    "--patch",
                    str(bundle / "accepted.patch"),
                    "--prepared-root",
                    str(prepared_root),
                    "--output",
                    str(output),
                    "--label",
                    case_id,
                    "--backend",
                    "docker",
                    "--container-image",
                    container_image,
                ],
                cwd=pr_replay_root,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                timeout=7200,
            )
            if result.returncode != 0:
                detail = result.stderr.strip() or result.stdout[-4000:].strip()
                return {"id": case_id, "passed": False, "runnerError": detail}
        record = read_json(result_path)
        if not isinstance(record, dict) or record.get("bundleId") != case_id:
            return {
                "id": case_id,
                "passed": False,
                "runnerError": "invalid result identity",
            }
        if not identity_path.is_file():
            write_json(
                identity_path,
                {**expected_identity, "resultSha256": sha256_file(result_path)},
            )
        return {
            "id": case_id,
            "passed": record.get("passed") is True,
            "durationMs": record.get("durationMs"),
            "resultSha256": sha256_file(result_path),
        }

    records: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {
            pool.submit(validate_case, entry): str(entry.get("id")) for entry in cases
        }
        for future in as_completed(futures):
            record = future.result()
            records[record["id"]] = record
            ordered = [
                records[str(entry.get("id"))]
                for entry in cases
                if str(entry.get("id")) in records
            ]
            write_json(
                output / "summary.json",
                {
                    "schemaVersion": 1,
                    "captureManifestSha256": capture_manifest_sha256,
                    "runnerIdentity": runner_identity,
                    "cases": ordered,
                },
            )
    return read_json(output / "summary.json")
