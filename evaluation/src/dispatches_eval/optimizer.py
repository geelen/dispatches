from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from .codex import CodexClient
from .prompting import encode_untrusted
from .util import EvaluationError, read_json, sha256_file, write_json


_ALLOWED_SKILL_REFERENCES = {
    "references/protocol.md",
    "references/evaluation.md",
    "references/reviewer.md",
}


def validate_candidate_skill(skill: str) -> None:
    """Apply installability and benchmark-contamination checks before replay."""
    normalized = skill.replace("\r\n", "\n")
    parts = normalized.split("---", 2)
    if len(parts) != 3 or parts[0].strip() or not parts[2].strip():
        raise EvaluationError(
            "Optimizer candidate needs complete YAML frontmatter and a body"
        )
    fields: dict[str, str] = {}
    for line in parts[1].strip().splitlines():
        key, separator, value = line.partition(":")
        if not separator or key.strip() in fields:
            raise EvaluationError("Optimizer candidate has invalid YAML frontmatter")
        fields[key.strip()] = value.strip().strip('"').strip("'")
    if set(fields) != {"name", "description"}:
        raise EvaluationError(
            "Optimizer candidate frontmatter must contain only name and description"
        )
    if fields["name"] != "dispatches" or not fields["description"]:
        raise EvaluationError(
            "Optimizer candidate must retain the dispatches name and description"
        )
    body = parts[2]
    if "references/protocol.md" not in body:
        raise EvaluationError(
            "Optimizer candidate must require reading references/protocol.md"
        )
    references = set(__import__("re").findall(r"references/[A-Za-z0-9._/-]+", body))
    unknown = references - _ALLOWED_SKILL_REFERENCES
    if unknown:
        raise EvaluationError(
            f"Optimizer candidate names unknown references: {sorted(unknown)}"
        )
    forbidden = (
        ".evaluation-runs",
        "public-2024.json",
        "judge score",
        "benchmark case",
    )
    if any(marker in normalized.lower() for marker in forbidden):
        raise EvaluationError(
            "Optimizer candidate contains benchmark-specific instructions"
        )


def propose_candidate(
    *,
    current_generator: Path,
    current_skill: Path,
    training_results: list[Path],
    optimizer_prompt: Path,
    candidate_schema: Path,
    client: CodexClient,
    model: str,
    effort: str,
    output: Path,
) -> dict[str, Any]:
    """Propose, but never auto-promote, a new generator/skill pair from training feedback."""
    feedback: list[dict[str, Any]] = []
    for path in training_results:
        result = read_json(path)
        if not isinstance(result, dict):
            raise EvaluationError(f"Invalid training result: {path}")
        feedback.append(
            {
                "caseId": result.get("caseId"),
                "preferred": result.get("preferred"),
                "orderConsistent": result.get("orderConsistent"),
                "integrityPassed": result.get("integrityPassed"),
                "replayWorkerModel": result.get("replayWorkerModel"),
                "judgeRationales": [
                    item.get("judgment", {}).get("rationale")
                    for item in result.get("passes", [])
                ],
                "unsupportedClaims": [
                    item.get("judgment", {}).get("unsupportedClaims")
                    for item in result.get("passes", [])
                ],
                "replayError": result.get("replayError"),
            }
        )
    template = optimizer_prompt.read_text(encoding="utf-8")
    prompt = (
        template.replace(
            "{{CURRENT_GENERATOR}}",
            encode_untrusted(current_generator.read_text(encoding="utf-8")),
        )
        .replace(
            "{{CURRENT_SKILL}}",
            encode_untrusted(current_skill.read_text(encoding="utf-8")),
        )
        .replace("{{AGGREGATE_TRAINING_FEEDBACK}}", encode_untrusted(feedback))
    )
    completion = client.complete(prompt, candidate_schema, model=model, effort=effort)
    candidate = completion.value
    generator = candidate.get("generatorPrompt")
    skill = candidate.get("skill")
    if (
        not isinstance(generator, str)
        or "{{COMMON_INPUTS}}" not in generator
        or "{{OPTIONAL_PROVENANCE}}" not in generator
    ):
        raise EvaluationError("Optimizer candidate omitted generator template markers")
    if (
        generator.count("{{COMMON_INPUTS}}") != 1
        or generator.count("{{OPTIONAL_PROVENANCE}}") != 1
    ):
        raise EvaluationError(
            "Optimizer candidate duplicated generator template markers"
        )
    if not isinstance(skill, str):
        raise EvaluationError("Optimizer candidate is not a complete SKILL.md")
    validate_candidate_skill(skill)
    if output.exists():
        raise EvaluationError(f"Optimizer output already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = output.with_name(f".{output.name}.tmp-{os.getpid()}")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()
    (staging / "pr-description.md").write_text(
        generator.rstrip() + "\n", encoding="utf-8"
    )
    (staging / "SKILL.md").write_text(skill.rstrip() + "\n", encoding="utf-8")
    manifest = {
        "schemaVersion": 1,
        "generatorSha256": sha256_file(staging / "pr-description.md"),
        "skillSha256": sha256_file(staging / "SKILL.md"),
        "parentGeneratorSha256": sha256_file(current_generator),
        "parentSkillSha256": sha256_file(current_skill),
        "optimizerPromptSha256": sha256_file(optimizer_prompt),
        "candidateSchemaSha256": sha256_file(candidate_schema),
        "trainingCases": [item.get("caseId") for item in feedback],
        "trainingResults": [
            {
                "caseId": item.get("caseId"),
                "sha256": sha256_file(path),
            }
            for item, path in zip(feedback, training_results, strict=True)
        ],
        "model": completion.model,
        "effort": completion.effort,
        "promptSha256": completion.prompt_sha256,
        "codexVersion": completion.codex_version,
        "runtimeIdentity": completion.runtime_identity,
        "codexSourceIdentity": completion.source_identity,
        "changeSummary": candidate.get("changeSummary"),
        "promotionStatus": "unpromoted",
    }
    write_json(staging / "candidate.json", manifest)
    staging.replace(output)
    return manifest
