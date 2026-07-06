from __future__ import annotations

import hashlib
from pathlib import Path
from statistics import mean
from typing import Any

from .artifacts import SealedCase
from .codex import CodexClient
from .evaluation import _score_for, generation_integrity, judge_pair, summarize_results
from .prompting import load_description, render_generator_prompt
from .util import (
    EvaluationError,
    read_json,
    safe_relative,
    sha256_file,
    sha256_text,
    write_json,
)


def generate_pair(
    *,
    case: SealedCase,
    prompt_path: Path,
    description_schema: Path,
    client: CodexClient,
    model: str,
    effort: str,
    output: Path,
    maximum_words: int,
) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    template = prompt_path.read_text(encoding="utf-8")
    base_order = [("baseline", False), ("handover", True)]
    order_key = f"{case.case_id}\0{sha256_file(prompt_path)}\0{case.manifest.get('handover', {}).get('skillSha256', '')}"
    if hashlib.sha256(order_key.encode()).digest()[0] & 1:
        base_order.reverse()
    repeat_records: list[dict[str, Any]] = []
    common_hash: str | None = None
    runtime_identities: set[str] = set()
    source_identities: set[str] = set()
    codex_versions: set[str] = set()
    for repeat_index in range(2):
        conditions = base_order if repeat_index == 0 else list(reversed(base_order))
        descriptions: dict[str, dict[str, str]] = {}
        completions: dict[str, Any] = {}
        common_hashes: dict[str, str] = {}
        for condition, with_handover in conditions:
            prompt, condition_common_hash = render_generator_prompt(
                case, template, with_handover=with_handover
            )
            common_hashes[condition] = condition_common_hash
            completion = client.complete(
                prompt, description_schema, model=model, effort=effort
            )
            path = output / f"repeat-{repeat_index + 1}-{condition}.json"
            write_json(path, completion.value)
            descriptions[condition] = load_description(path)
            runtime_identities.add(completion.runtime_identity)
            if completion.source_identity:
                source_identities.add(completion.source_identity)
            codex_versions.add(completion.codex_version)
            completions[condition] = {
                "model": completion.model,
                "effort": completion.effort,
                "promptSha256": completion.prompt_sha256,
                "codexVersion": completion.codex_version,
                "runtimeIdentity": completion.runtime_identity,
                "codexSourceIdentity": completion.source_identity,
                "outputPath": path.name,
                "outputSha256": sha256_file(path),
            }
        integrity = generation_integrity(
            case=case,
            baseline_common_hash=common_hashes["baseline"],
            handover_common_hash=common_hashes["handover"],
            baseline=descriptions["baseline"],
            handover=descriptions["handover"],
            maximum_words=maximum_words,
        )
        repeat_records.append(
            {
                "repeat": repeat_index + 1,
                "generationOrder": [condition for condition, _ in conditions],
                "completions": completions,
                "integrity": integrity,
            }
        )
        common_hash = common_hash or common_hashes["baseline"]
    if len(runtime_identities) != 1:
        raise EvaluationError("Paired generation crossed inference runtime identities")
    if len(source_identities) > 1:
        raise EvaluationError("Paired generation crossed Codex source identities")
    if len(codex_versions) != 1:
        raise EvaluationError("Paired generation crossed Codex versions")
    manifest = {
        "schemaVersion": 1,
        "caseId": case.case_id,
        "caseManifestSha256": sha256_file(case.root / "case.json"),
        "generatorPromptSha256": sha256_file(prompt_path),
        "descriptionSchemaSha256": sha256_file(description_schema),
        "model": model,
        "effort": effort,
        "maximumWords": maximum_words,
        "runtimeIdentity": next(iter(runtime_identities)),
        "codexVersion": next(iter(codex_versions)),
        "codexSourceIdentity": (
            next(iter(source_identities)) if source_identities else None
        ),
        "commonContextSha256": common_hash,
        "counterbalancedRepeats": 2,
        "repeats": repeat_records,
        "integrity": {
            "passed": all(item["integrity"]["passed"] for item in repeat_records)
        },
    }
    write_json(output / "generation.json", manifest)
    return manifest


def validate_generation_artifacts(
    *, case: SealedCase, generation_directory: Path
) -> dict[str, Any]:
    """Validate retained generation identities and every referenced output."""
    generation = read_json(generation_directory / "generation.json")
    if not isinstance(generation, dict) or generation.get("caseId") != case.case_id:
        raise EvaluationError("Generation manifest does not match the sealed case")
    if generation.get("caseManifestSha256") != sha256_file(case.root / "case.json"):
        raise EvaluationError("Sealed case changed after paired generation")
    repeats = generation.get("repeats")
    if not isinstance(repeats, list) or len(repeats) != 2:
        raise EvaluationError(
            "Generation manifest must contain two counterbalanced repeats"
        )
    runtime_identities: set[str] = set()
    source_identities: set[str] = set()
    codex_versions: set[str] = set()
    for repeat in repeats:
        if not isinstance(repeat, dict) or not isinstance(
            repeat.get("completions"), dict
        ):
            raise EvaluationError("Generation repeat has no completion identities")
        for condition in ("baseline", "handover"):
            identity = repeat["completions"].get(condition)
            if not isinstance(identity, dict) or not isinstance(
                identity.get("outputPath"), str
            ):
                raise EvaluationError(
                    f"Generation repeat has no {condition} output identity"
                )
            path = safe_relative(generation_directory, identity["outputPath"])
            if identity.get("outputSha256") != sha256_file(path):
                raise EvaluationError(
                    f"{condition} description changed after generation"
                )
            load_description(path)
            runtime = identity.get("runtimeIdentity")
            version = identity.get("codexVersion")
            source = identity.get("codexSourceIdentity")
            if isinstance(runtime, str) and runtime:
                runtime_identities.add(runtime)
            if isinstance(version, str) and version:
                codex_versions.add(version)
            if isinstance(source, str) and source:
                source_identities.add(source)
    if runtime_identities != {generation.get("runtimeIdentity")}:
        raise EvaluationError(
            "Generation completion runtime identities are inconsistent"
        )
    if len(codex_versions) != 1:
        raise EvaluationError("Generation completion Codex versions are inconsistent")
    if generation.get("codexVersion") not in (None, next(iter(codex_versions))):
        raise EvaluationError("Generation Codex version identity is inconsistent")
    manifest_source = generation.get("codexSourceIdentity")
    if manifest_source is not None and source_identities != {manifest_source}:
        raise EvaluationError("Generation Codex source identity is inconsistent")
    return generation


def _generation_repeat_consistency(
    repeat_judgments: list[dict[str, Any]],
) -> dict[str, bool]:
    factual_stable = True
    unsupported_stable = True
    for condition in ("baseline", "handover"):
        repeat_scores: list[dict[str, float]] = []
        repeat_unsupported: list[bool] = []
        for repeat in repeat_judgments:
            passes = repeat["passes"]
            scores = [_score_for(item, condition) for item in passes]
            repeat_scores.append(
                {
                    dimension: mean(item[dimension] for item in scores)
                    for dimension in ("factualSupport", "validationAccuracy")
                }
            )
            repeat_unsupported.append(
                any(
                    bool(
                        item["judgment"]
                        .get("unsupportedClaims", {})
                        .get("A" if item["order"][0] == condition else "B", [])
                    )
                    for item in passes
                )
            )
        for dimension in ("factualSupport", "validationAccuracy"):
            factual_stable &= (
                abs(repeat_scores[0][dimension] - repeat_scores[1][dimension]) <= 1
            )
        unsupported_stable &= repeat_unsupported[0] == repeat_unsupported[1]
    return {
        "factualScoresStable": factual_stable,
        "unsupportedClaimSignalStable": unsupported_stable,
    }


def evaluate_case(
    *,
    case: SealedCase,
    generation_directory: Path,
    judge_prompt: Path,
    judgment_schema: Path,
    client: CodexClient,
    model: str,
    effort: str,
    seed: str,
    output: Path,
) -> dict[str, Any]:
    generation = validate_generation_artifacts(
        case=case, generation_directory=generation_directory
    )
    repeats = generation.get("repeats")
    assert isinstance(repeats, list)
    repeat_judgments: list[dict[str, Any]] = []
    all_passes: list[dict[str, Any]] = []
    for repeat in repeats:
        if not isinstance(repeat, dict) or not isinstance(
            repeat.get("completions"), dict
        ):
            raise EvaluationError("Generation repeat has no completion identities")
        descriptions: dict[str, dict[str, str]] = {}
        for condition in ("baseline", "handover"):
            identity = repeat["completions"].get(condition)
            if not isinstance(identity, dict) or not isinstance(
                identity.get("outputPath"), str
            ):
                raise EvaluationError(
                    f"Generation repeat has no {condition} output identity"
                )
            path = safe_relative(generation_directory, identity["outputPath"])
            if identity.get("outputSha256") != sha256_file(path):
                raise EvaluationError(
                    f"{condition} description changed after generation"
                )
            descriptions[condition] = load_description(path)
        repeat_number = repeat.get("repeat")
        result = judge_pair(
            case=case,
            baseline=descriptions["baseline"],
            handover=descriptions["handover"],
            template=judge_prompt.read_text(encoding="utf-8"),
            schema=judgment_schema,
            client=client,
            model=model,
            effort=effort,
            seed=f"{seed}:generation-repeat-{repeat_number}",
        )
        all_passes.extend(result.passes)
        repeat_judgments.append(
            {
                "repeat": repeat_number,
                "generationOrder": repeat.get("generationOrder"),
                "preferred": result.preferred,
                "judgeOrderConsistent": result.order_consistent,
                "judgeConsistencyChecks": result.consistency_checks,
                "passes": list(result.passes),
            }
        )
    preferences = {item["preferred"] for item in repeat_judgments}
    stable = len(preferences) == 1
    judges_consistent = all(item["judgeOrderConsistent"] for item in repeat_judgments)
    repeat_consistency = _generation_repeat_consistency(repeat_judgments)
    judge_runtime_identities = {
        item.get("runtimeIdentity")
        for item in all_passes
        if item.get("runtimeIdentity")
    }
    if len(judge_runtime_identities) != 1:
        raise EvaluationError("Blind judging crossed inference runtime identities")
    judge_versions = {
        item.get("codexVersion") for item in all_passes if item.get("codexVersion")
    }
    judge_source_identities = {
        item.get("codexSourceIdentity")
        for item in all_passes
        if item.get("codexSourceIdentity")
    }
    if len(judge_versions) != 1:
        raise EvaluationError("Blind judging crossed Codex versions")
    if len(judge_source_identities) > 1:
        raise EvaluationError("Blind judging crossed Codex source identities")
    record = {
        "schemaVersion": 1,
        "caseId": case.case_id,
        "preferred": repeat_judgments[0]["preferred"] if stable else "tie",
        "orderConsistent": judges_consistent
        and stable
        and all(repeat_consistency.values()),
        "judgeOrderConsistent": judges_consistent,
        "generationOrderStable": stable,
        "generationRepeatConsistencyChecks": repeat_consistency,
        "integrityPassed": generation.get("integrity", {}).get("passed") is True,
        "humanComparable": case.manifest.get("integrity", {}).get(
            "referencePatchEquivalentToReplay"
        )
        is True,
        "replayWorkerModel": case.manifest.get("replayProfile", {}).get("workerModel"),
        "passes": all_passes,
        "repeats": repeat_judgments,
        "judgePromptSha256": sha256_file(judge_prompt),
        "judgmentSchemaSha256": sha256_file(judgment_schema),
        "generationManifestSha256": sha256_file(
            generation_directory / "generation.json"
        ),
        "judgeModel": model,
        "judgeEffort": effort,
        "judgeRuntimeIdentity": next(iter(judge_runtime_identities)),
        "judgeCodexVersion": next(iter(judge_versions)),
        "judgeCodexSourceIdentity": (
            next(iter(judge_source_identities)) if judge_source_identities else None
        ),
        "seedSha256": sha256_text(seed),
    }
    write_json(output, record)
    return record


def load_case_manifest(path: Path) -> list[Path]:
    value = read_json(path)
    if not isinstance(value, dict) or not isinstance(value.get("cases"), list):
        raise EvaluationError("Case manifest must contain a cases array")
    paths: list[Path] = []
    for entry in value["cases"]:
        candidate = entry.get("path") if isinstance(entry, dict) else entry
        if not isinstance(candidate, str):
            raise EvaluationError("Each case manifest entry needs a path")
        paths.append((path.parent / candidate).resolve())
    return paths


def summarize_files(paths: list[Path], *, minimum_cases: int = 8) -> dict[str, Any]:
    records = [read_json(path) for path in paths]
    if not all(isinstance(record, dict) for record in records):
        raise EvaluationError("Every result must be a JSON object")
    return summarize_results(records, minimum_cases=minimum_cases)
