from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from .artifacts import load_case
from .codex import CodexClient
from .experiment import evaluate_case, generate_pair, validate_generation_artifacts
from .evaluation import summarize_results
from .optimizer import propose_candidate, validate_candidate_skill
from .replay import (
    ReplayProfile,
    replay_source_identity,
    run_replay_and_export,
    validate_replay_profile,
)
from .util import (
    EvaluationError,
    read_json,
    sha256_file,
    sha256_text,
    sha256_tree,
    write_json,
)


SPLITS = ("train", "development", "test")


def _resolve(base: Path, value: Any, label: str) -> Path:
    if not isinstance(value, str) or not value:
        raise EvaluationError(f"{label} must be a path string")
    path = Path(value).expanduser()
    return (base / path).resolve() if not path.is_absolute() else path.resolve()


def _slug(value: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-.")
    if not normalized:
        raise EvaluationError(f"Cannot form a safe identifier from {value!r}")
    return f"{normalized[:60]}-{sha256_text(value)[:12]}"


def _copy_exact(source: Path, destination: Path) -> None:
    if destination.exists():
        if sha256_file(source) != sha256_file(destination):
            raise EvaluationError(f"Resume input changed: {destination}")
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)


def _load_config(path: Path) -> dict[str, Any]:
    value = read_json(path)
    if not isinstance(value, dict) or value.get("schemaVersion") != 1:
        raise EvaluationError("Optimization config must be a schemaVersion 1 object")
    cases = value.get("cases")
    if not isinstance(cases, list) or not cases:
        raise EvaluationError("Optimization config must contain at least one case")
    ids: set[str] = set()
    slugs: set[str] = set()
    seen_splits: set[str] = set()
    for entry in cases:
        if not isinstance(entry, dict):
            raise EvaluationError("Every case must be an object")
        case_id = entry.get("id")
        split = entry.get("split")
        if not isinstance(case_id, str) or not case_id:
            raise EvaluationError("Every case needs a non-empty string id")
        if case_id in ids:
            raise EvaluationError(f"Duplicate case id: {case_id}")
        slug = _slug(case_id)
        if slug in slugs:
            raise EvaluationError(f"Case output path collision: {case_id}")
        if split not in SPLITS:
            raise EvaluationError(f"Unknown split for {case_id}: {split}")
        ids.add(case_id)
        slugs.add(slug)
        seen_splits.add(split)
    missing = set(SPLITS) - seen_splits
    if missing:
        raise EvaluationError(
            f"Optimization config needs train, development, and test cases; missing {sorted(missing)}"
        )
    return value


def _summary_object(paths: list[Path], minimum_cases: int) -> dict[str, Any]:
    records = [read_json(path) for path in paths]
    if not all(isinstance(record, dict) for record in records):
        raise EvaluationError("Invalid judgment record")
    return summarize_results(records, minimum_cases=minimum_cases)


def _require_resume_identity(
    existing: Any, expected: dict[str, Any], label: str
) -> None:
    if not isinstance(existing, dict):
        raise EvaluationError(f"Invalid resumed {label}")
    mismatches = [key for key, value in expected.items() if existing.get(key) != value]
    if mismatches:
        raise EvaluationError(f"{label} identity changed at: {', '.join(mismatches)}")


def _training_result_identities(paths: list[Path]) -> list[dict[str, str]]:
    identities: list[dict[str, str]] = []
    for path in paths:
        value = read_json(path)
        if not isinstance(value, dict) or not isinstance(value.get("caseId"), str):
            raise EvaluationError(f"Invalid training result: {path}")
        identities.append({"caseId": value["caseId"], "sha256": sha256_file(path)})
    return identities


def _validate_candidate_files(generator: Path, skill: Path) -> None:
    if not generator.is_file() or not skill.is_file():
        raise EvaluationError("Resumed optimizer candidate files are incomplete")
    template = generator.read_text(encoding="utf-8")
    for marker in ("{{COMMON_INPUTS}}", "{{OPTIONAL_PROVENANCE}}"):
        if template.count(marker) != 1:
            raise EvaluationError(
                f"Resumed optimizer candidate must contain {marker} exactly once"
            )
    validate_candidate_skill(skill.read_text(encoding="utf-8"))


def _write_artifact_identity(artifact: Path, sidecar: Path) -> None:
    write_json(
        sidecar,
        {"schemaVersion": 1, "artifactSha256": sha256_file(artifact)},
    )


def _require_artifact_identity(artifact: Path, sidecar: Path, label: str) -> None:
    if not sidecar.is_file():
        raise EvaluationError(f"Resumed {label} has no integrity sidecar")
    _require_resume_identity(
        read_json(sidecar),
        {"schemaVersion": 1, "artifactSha256": sha256_file(artifact)},
        f"{label} integrity",
    )


def _selection_pool(
    summaries: list[dict[str, Any]],
    *,
    training_minimum: int,
    development_minimum: int,
) -> tuple[list[dict[str, Any]], str]:
    complete = [
        item
        for item in summaries
        if item["train"]["eligibleCases"] >= training_minimum
        and item["development"]["eligibleCases"] >= development_minimum
        and item["baselineNonRegression"]
    ]
    if complete:
        return complete, "complete-cohorts"
    development_complete = [
        item
        for item in summaries
        if item["development"]["eligibleCases"] >= development_minimum
        and item["baselineNonRegression"]
    ]
    if development_complete:
        return development_complete, "diagnostic-subminimum-training"
    return summaries, "diagnostic-ineligible-development"


def run_optimization_loop(
    *,
    config_path: Path,
    output: Path,
    client: CodexClient,
    iterations_override: int | None = None,
) -> dict[str, Any]:
    """Optimize on train/development, then evaluate one champion once on test."""
    config_path = config_path.resolve()
    config = _load_config(config_path)
    base = config_path.parent
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    snapshot = output / "config.snapshot.json"
    if snapshot.is_file() and read_json(snapshot) != config:
        raise EvaluationError("Optimization config changed after this run was created")
    if not snapshot.is_file():
        write_json(snapshot, config)

    pr_replay_root = _resolve(base, config.get("prReplayRoot"), "prReplayRoot")
    prepared_root = _resolve(base, config.get("preparedRoot"), "preparedRoot")
    references = _resolve(
        base, config.get("references", "../../references"), "references"
    )
    worker_instruction_suffix = _resolve(
        base,
        config.get("workerInstructionSuffix", "../prompts/replay-worker-suffix.md"),
        "workerInstructionSuffix",
    )
    generator = _resolve(base, config.get("initialGenerator"), "initialGenerator")
    skill = _resolve(base, config.get("initialSkill"), "initialSkill")
    description_schema = _resolve(
        base, config.get("descriptionSchema"), "descriptionSchema"
    )
    judgment_schema = _resolve(base, config.get("judgmentSchema"), "judgmentSchema")
    candidate_schema = _resolve(base, config.get("candidateSchema"), "candidateSchema")
    judge_prompt = _resolve(base, config.get("judgePrompt"), "judgePrompt")
    optimizer_prompt = _resolve(base, config.get("optimizerPrompt"), "optimizerPrompt")
    models = config.get("models")
    if not isinstance(models, dict):
        raise EvaluationError("models must be an object")
    inference_image = str(
        config.get("inferenceContainerImage", "pr-replay-runtime:latest")
    )
    if client.container_image != inference_image:
        raise EvaluationError(
            f"Configured inference image {inference_image} does not match client image {client.container_image}"
        )
    inference_runtime = client.runtime_identity()
    source_identity_method = getattr(client, "source_identity", None)
    inference_source_identity = (
        source_identity_method() if callable(source_identity_method) else None
    )
    version_method = getattr(client, "version", None)
    inference_codex_version = version_method() if callable(version_method) else None
    worker_image = str(config.get("workerContainerImage", "pr-replay-runtime:latest"))
    seed = str(config.get("seed", "dispatches-eval-v1"))
    iterations = (
        int(config.get("iterations", 1))
        if iterations_override is None
        else iterations_override
    )
    if iterations < 1:
        raise EvaluationError("iterations must be positive")
    references_tree_sha256 = sha256_tree(references)
    run_identity_path = output / "run.identity.json"
    run_identity = {
        "schemaVersion": 1,
        "configSnapshotSha256": sha256_file(snapshot),
        "effectiveIterations": iterations,
        "referencesTreeSha256": references_tree_sha256,
        "inferenceRuntimeIdentity": inference_runtime,
        "inferenceCodexVersion": inference_codex_version,
        "inferenceCodexSourceIdentity": inference_source_identity,
    }
    final_test_started = (output / "final-test").exists()
    if run_identity_path.is_file():
        _require_resume_identity(
            read_json(run_identity_path), run_identity, "optimization run"
        )
    else:
        if final_test_started:
            completed_iterations = len(
                list(output.glob("iteration-[0-9][0-9][0-9]/summary.json"))
            )
            if completed_iterations != iterations:
                raise EvaluationError(
                    "Cannot adopt a locked test with a different effective iteration count"
                )
        write_json(run_identity_path, run_identity)
    maximum_words = int(config.get("maximumDescriptionWords", 500))
    case_entries: list[dict[str, Any]] = config["cases"]
    split_entries = {
        split: [item for item in case_entries if item["split"] == split]
        for split in SPLITS
    }
    training_minimum = int(
        config.get("minimumEligibleTrainingCases", len(split_entries["train"]))
    )
    development_minimum = int(
        config.get("minimumEligibleDevelopmentCases", len(split_entries["development"]))
    )
    test_minimum = int(
        config.get("minimumEligibleTestCases", len(split_entries["test"]))
    )
    summaries: list[dict[str, Any]] = []
    candidate_paths: dict[int, tuple[Path, Path]] = {}

    def run_cases(
        *,
        directory: Path,
        entries: list[dict[str, Any]],
        candidate_generator: Path,
        candidate_skill: Path,
        run_label: str,
        allow_execution: bool = True,
    ) -> list[tuple[dict[str, Any], Path]]:
        results: list[tuple[dict[str, Any], Path]] = []
        generator_model = str(models.get("generator", "gpt-5.4-mini"))
        generator_effort = str(config.get("generatorEffort", "high"))
        judge_model = str(models.get("judge", "gpt-5.6-sol"))
        judge_effort = str(config.get("judgeEffort", "xhigh"))
        judge_seed = f"{seed}:{run_label}"
        for case_entry in entries:
            case_id = case_entry["id"]
            replay_profile = ReplayProfile(
                worker_model=str(
                    case_entry.get("workerModel", models.get("worker", "gpt-5.4-mini"))
                ),
                supervisor_model=str(
                    case_entry.get(
                        "supervisorModel", models.get("supervisor", "gpt-5.6-sol")
                    )
                ),
                worker_effort=str(
                    case_entry.get("workerEffort", config.get("workerEffort", "xhigh"))
                ),
                supervisor_effort=str(
                    case_entry.get(
                        "supervisorEffort", config.get("supervisorEffort", "xhigh")
                    )
                ),
                max_turns=int(case_entry.get("maxTurns", config.get("maxTurns", 8))),
                trial=int(case_entry.get("trial", config.get("trial", 1))),
            )
            bundle = _resolve(base, case_entry.get("bundle"), f"cases.{case_id}.bundle")
            case_root = directory / "cases" / _slug(case_id)
            sealed_path = case_root / "replay" / "case"
            result_path = case_root / "judgment.json"
            result_identity_path = case_root / "judgment.identity.json"
            dispatch_ref = (
                f"refs/dispatches/v1/session/eval-{_slug(run_label)}-{_slug(case_id)}"
            )
            replay_identity = replay_source_identity(
                pr_replay_root=pr_replay_root,
                bundle=bundle,
                skill_path=candidate_skill,
                references=references,
                worker_instruction_suffix=worker_instruction_suffix,
                dispatch_ref=dispatch_ref,
                profile=replay_profile,
                worker_container_image=worker_image,
            )
            replay_error_identity = {
                "recordType": "replay-error",
                "caseId": case_id,
                "replayIdentity": replay_identity,
                "candidateSkillSha256": sha256_file(candidate_skill),
                "seedSha256": sha256_text(judge_seed),
            }
            if replay_identity["referencesTreeSha256"] != references_tree_sha256:
                raise EvaluationError(
                    "References changed after the optimization run began"
                )
            if not (sealed_path / "case.json").is_file() and not result_path.is_file():
                if not allow_execution:
                    raise EvaluationError(
                        f"Optimization case {case_id} is incomplete after the locked test began"
                    )
                try:
                    run_replay_and_export(
                        pr_replay_root=pr_replay_root,
                        bundle=bundle,
                        output=case_root / "replay",
                        prepared_root=prepared_root,
                        skill_path=candidate_skill,
                        references=references,
                        worker_instruction_suffix=worker_instruction_suffix,
                        dispatch_ref=dispatch_ref,
                        profile=replay_profile,
                        worker_container_image=worker_image,
                    )
                except EvaluationError as error:
                    write_json(
                        result_path,
                        {
                            "schemaVersion": 1,
                            **replay_error_identity,
                            "preferred": "tie",
                            "orderConsistent": False,
                            "integrityPassed": False,
                            "humanComparable": False,
                            "passes": [],
                            "replayError": str(error),
                            "replayWorkerModel": replay_profile.worker_model,
                        },
                    )
                    _write_artifact_identity(result_path, result_identity_path)
            if result_path.is_file() and not (sealed_path / "case.json").is_file():
                _require_resume_identity(
                    read_json(result_path),
                    replay_error_identity,
                    f"terminal replay error for {case_id}",
                )
                _require_artifact_identity(
                    result_path,
                    result_identity_path,
                    f"terminal replay error for {case_id}",
                )
                results.append((case_entry, result_path))
                continue
            validate_replay_profile(
                output=case_root / "replay",
                pr_replay_root=pr_replay_root,
                bundle=bundle,
                skill_path=candidate_skill,
                references=references,
                worker_instruction_suffix=worker_instruction_suffix,
                dispatch_ref=dispatch_ref,
                profile=replay_profile,
                worker_container_image=worker_image,
            )
            case = load_case(sealed_path)
            if case.case_id != case_id:
                raise EvaluationError(
                    f"Configured case {case_id} loaded bundle case {case.case_id}"
                )
            generation_dir = case_root / "generation"
            generation_manifest = generation_dir / "generation.json"
            expected_generation = {
                "caseId": case_id,
                "caseManifestSha256": sha256_file(case.root / "case.json"),
                "generatorPromptSha256": sha256_file(candidate_generator),
                "descriptionSchemaSha256": sha256_file(description_schema),
                "model": generator_model,
                "effort": generator_effort,
                "maximumWords": maximum_words,
                "runtimeIdentity": inference_runtime,
            }
            if inference_codex_version is not None:
                expected_generation["codexVersion"] = inference_codex_version
            if inference_source_identity is not None:
                expected_generation["codexSourceIdentity"] = inference_source_identity
            if generation_manifest.is_file():
                retained_generation = read_json(generation_manifest)
                _require_resume_identity(
                    retained_generation,
                    expected_generation,
                    f"generation for {case_id}",
                )
            else:
                if not allow_execution:
                    raise EvaluationError(
                        f"Generation for {case_id} is incomplete after the locked test began"
                    )
                generate_pair(
                    case=case,
                    prompt_path=candidate_generator,
                    description_schema=description_schema,
                    client=client,
                    model=generator_model,
                    effort=generator_effort,
                    output=generation_dir,
                    maximum_words=maximum_words,
                )
                _require_resume_identity(
                    read_json(generation_manifest),
                    expected_generation,
                    f"generation for {case_id}",
                )
            validated_generation = validate_generation_artifacts(
                case=case, generation_directory=generation_dir
            )
            if inference_codex_version is not None:
                retained_versions = {
                    completion.get("codexVersion")
                    for repeat in validated_generation.get("repeats", [])
                    for completion in repeat.get("completions", {}).values()
                    if isinstance(completion, dict)
                }
                if retained_versions != {inference_codex_version}:
                    raise EvaluationError(
                        f"Generation Codex version changed for {case_id}"
                    )
            expected_judgment = {
                "caseId": case_id,
                "judgePromptSha256": sha256_file(judge_prompt),
                "judgmentSchemaSha256": sha256_file(judgment_schema),
                "generationManifestSha256": sha256_file(generation_manifest),
                "judgeModel": judge_model,
                "judgeEffort": judge_effort,
                "judgeRuntimeIdentity": inference_runtime,
                "seedSha256": sha256_text(judge_seed),
            }
            if inference_codex_version is not None:
                expected_judgment["judgeCodexVersion"] = inference_codex_version
            if inference_source_identity is not None:
                expected_judgment["judgeCodexSourceIdentity"] = (
                    inference_source_identity
                )
            if result_path.is_file():
                retained_judgment = read_json(result_path)
                _require_resume_identity(
                    retained_judgment,
                    expected_judgment,
                    f"judgment for {case_id}",
                )
                if inference_codex_version is not None:
                    judgment_versions = {
                        item.get("codexVersion")
                        for item in retained_judgment.get("passes", [])
                        if isinstance(item, dict)
                    }
                    if judgment_versions != {inference_codex_version}:
                        raise EvaluationError(
                            f"Judgment Codex version changed for {case_id}"
                        )
                _require_artifact_identity(
                    result_path,
                    result_identity_path,
                    f"judgment for {case_id}",
                )
            else:
                if not allow_execution:
                    raise EvaluationError(
                        f"Judgment for {case_id} is incomplete after the locked test began"
                    )
                evaluate_case(
                    case=case,
                    generation_directory=generation_dir,
                    judge_prompt=judge_prompt,
                    judgment_schema=judgment_schema,
                    client=client,
                    model=judge_model,
                    effort=judge_effort,
                    seed=judge_seed,
                    output=result_path,
                )
                _require_resume_identity(
                    read_json(result_path),
                    expected_judgment,
                    f"judgment for {case_id}",
                )
                _write_artifact_identity(result_path, result_identity_path)
            results.append((case_entry, result_path))
        return results

    def require_proposal(
        *,
        proposal: Path,
        parent_generator: Path,
        parent_skill: Path,
        training_results: list[Path],
        iteration: int,
    ) -> tuple[Path, Path]:
        candidate_manifest = proposal / "candidate.json"
        candidate_generator = proposal / "pr-description.md"
        candidate_skill = proposal / "SKILL.md"
        if not candidate_manifest.is_file():
            raise EvaluationError(
                f"Missing optimizer proposal for completed iteration {iteration}"
            )
        _validate_candidate_files(candidate_generator, candidate_skill)
        retained = read_json(candidate_manifest)
        expected: dict[str, Any] = {
            "parentGeneratorSha256": sha256_file(parent_generator),
            "parentSkillSha256": sha256_file(parent_skill),
            "optimizerPromptSha256": sha256_file(optimizer_prompt),
            "candidateSchemaSha256": sha256_file(candidate_schema),
            "generatorSha256": sha256_file(candidate_generator),
            "skillSha256": sha256_file(candidate_skill),
            "trainingResults": _training_result_identities(training_results),
            "model": str(models.get("optimizer", "gpt-5.6-sol")),
            "effort": str(config.get("optimizerEffort", "xhigh")),
            "runtimeIdentity": inference_runtime,
        }
        if inference_codex_version is not None:
            expected["codexVersion"] = inference_codex_version
        if inference_source_identity is not None:
            expected["codexSourceIdentity"] = inference_source_identity
        _require_resume_identity(
            retained, expected, f"optimizer proposal for iteration {iteration}"
        )
        return candidate_generator, candidate_skill

    for iteration in range(iterations):
        directory = output / f"iteration-{iteration:03d}"
        iteration_generator = directory / "inputs" / "pr-description.md"
        iteration_skill = directory / "inputs" / "SKILL.md"
        _copy_exact(generator, iteration_generator)
        _copy_exact(skill, iteration_skill)
        candidate_paths[iteration] = (iteration_generator, iteration_skill)
        if final_test_started:
            summary_path = directory / "summary.json"
            if not summary_path.is_file():
                raise EvaluationError(
                    "Optimization cannot continue after the locked test begins"
                )
            _require_artifact_identity(
                summary_path,
                directory / "summary.identity.json",
                f"locked iteration {iteration} summary",
            )
            locked_results = run_cases(
                directory=directory,
                entries=split_entries["train"] + split_entries["development"],
                candidate_generator=iteration_generator,
                candidate_skill=iteration_skill,
                run_label=f"iteration-{iteration:03d}",
                allow_execution=False,
            )
            retained_summary = read_json(summary_path)
            _require_resume_identity(
                retained_summary,
                {
                    "iteration": iteration,
                    "generatorSha256": sha256_file(iteration_generator),
                    "skillSha256": sha256_file(iteration_skill),
                },
                f"locked iteration {iteration}",
            )
            summaries.append(retained_summary)
            if iteration + 1 < iterations:
                training_results = [
                    path for entry, path in locked_results if entry["split"] == "train"
                ]
                generator, skill = require_proposal(
                    proposal=directory / "proposal",
                    parent_generator=iteration_generator,
                    parent_skill=iteration_skill,
                    training_results=training_results,
                    iteration=iteration,
                )
            continue
        optimized_entries = split_entries["train"] + split_entries["development"]
        case_results = run_cases(
            directory=directory,
            entries=optimized_entries,
            candidate_generator=iteration_generator,
            candidate_skill=iteration_skill,
            run_label=f"iteration-{iteration:03d}",
        )
        paths_by_split = {
            split: [path for entry, path in case_results if entry["split"] == split]
            for split in ("train", "development")
        }
        train = _summary_object(paths_by_split["train"], training_minimum)
        development = _summary_object(
            paths_by_split["development"], development_minimum
        )
        full = _summary_object(
            paths_by_split["train"] + paths_by_split["development"],
            training_minimum + development_minimum,
        )
        if summaries:
            anchor = summaries[0]
            baseline_non_regression = all(
                current["meanBaselineTotalScore"] is not None
                and anchor[split]["meanBaselineTotalScore"] is not None
                and current["meanBaselineTotalScore"]
                >= anchor[split]["meanBaselineTotalScore"]
                for split, current in (("train", train), ("development", development))
            )
        else:
            baseline_non_regression = True
        summary = {
            "schemaVersion": 1,
            "iteration": iteration,
            "generatorSha256": sha256_file(iteration_generator),
            "skillSha256": sha256_file(iteration_skill),
            "generatorWords": len(
                iteration_generator.read_text(encoding="utf-8").split()
            ),
            "skillWords": len(iteration_skill.read_text(encoding="utf-8").split()),
            "full": full,
            "train": train,
            "development": development,
            "baselineNonRegression": baseline_non_regression,
            "promotionEligible": train["promote"]
            and development["promote"]
            and baseline_non_regression,
        }
        summaries.append(summary)
        if train["eligibleCases"] < training_minimum:
            summary["optimizerDiagnosticWarning"] = (
                "minimum eligible training cohort not met; replay errors and unstable "
                "judgments may inform a diagnostic proposal, but it and the locked-test "
                "result cannot be promoted"
            )
        write_json(directory / "summary.json", summary)
        _write_artifact_identity(
            directory / "summary.json", directory / "summary.identity.json"
        )
        if iteration + 1 < iterations:
            proposal = directory / "proposal"
            candidate_manifest = proposal / "candidate.json"
            if candidate_manifest.is_file():
                generator, skill = require_proposal(
                    proposal=proposal,
                    parent_generator=iteration_generator,
                    parent_skill=iteration_skill,
                    training_results=paths_by_split["train"],
                    iteration=iteration,
                )
            else:
                propose_candidate(
                    current_generator=iteration_generator,
                    current_skill=iteration_skill,
                    training_results=paths_by_split["train"],
                    optimizer_prompt=optimizer_prompt,
                    candidate_schema=candidate_schema,
                    client=client,
                    model=str(models.get("optimizer", "gpt-5.6-sol")),
                    effort=str(config.get("optimizerEffort", "xhigh")),
                    output=proposal,
                )
                generator, skill = require_proposal(
                    proposal=proposal,
                    parent_generator=iteration_generator,
                    parent_skill=iteration_skill,
                    training_results=paths_by_split["train"],
                    iteration=iteration,
                )

    selectable, selection_mode = _selection_pool(
        summaries,
        training_minimum=training_minimum,
        development_minimum=development_minimum,
    )
    champion: dict[str, Any] | None = None
    if selectable:
        best_net_wins = max(
            item["development"]["wins"] - item["development"]["losses"]
            for item in selectable
        )
        best_score_delta = max(
            item["development"]["meanTotalScoreDelta"] or 0
            for item in selectable
            if item["development"]["wins"] - item["development"]["losses"]
            == best_net_wins
        )
        margin = float(config.get("developmentNoninferiorityScoreMargin", 0.5))
        noninferior = [
            item
            for item in selectable
            if item["development"]["wins"] - item["development"]["losses"]
            == best_net_wins
            and (item["development"]["meanTotalScoreDelta"] or 0)
            >= best_score_delta - margin
        ]
        champion = min(
            noninferior,
            key=lambda item: (
                item["skillWords"] + item["generatorWords"],
                item["skillWords"],
                item["generatorWords"],
                item["iteration"],
            ),
        )
    promotion: dict[str, Any] = {
        "schemaVersion": 1,
        "status": "no-eligible-development-candidate",
    }
    test_summary: dict[str, Any] | None = None
    if champion is not None:
        index = int(champion["iteration"])
        champion_generator, champion_skill = candidate_paths[index]
        test_directory = output / "final-test"
        test_generator = test_directory / "inputs" / "pr-description.md"
        test_skill = test_directory / "inputs" / "SKILL.md"
        _copy_exact(champion_generator, test_generator)
        _copy_exact(champion_skill, test_skill)
        test_results = run_cases(
            directory=test_directory,
            entries=split_entries["test"],
            candidate_generator=test_generator,
            candidate_skill=test_skill,
            run_label=f"final-test-champion-{index:03d}",
        )
        test_summary = _summary_object([path for _, path in test_results], test_minimum)
        write_json(test_directory / "summary.json", test_summary)
        _write_artifact_identity(
            test_directory / "summary.json",
            test_directory / "summary.identity.json",
        )
        promotion = {
            "schemaVersion": 1,
            "status": (
                "champion-rejected-on-test"
                if champion["promotionEligible"]
                else "champion-rejected-on-development"
            ),
            "iteration": index,
            "generatorSha256": champion["generatorSha256"],
            "skillSha256": champion["skillSha256"],
            "developmentPromotionEligible": champion["promotionEligible"],
            "selectionMode": selection_mode,
            "test": test_summary,
            "developmentNoninferiorityScoreMargin": float(
                config.get("developmentNoninferiorityScoreMargin", 0.5)
            ),
        }
        if champion["promotionEligible"] and test_summary["promote"]:
            promoted = output / "promoted"
            promoted.mkdir(exist_ok=True)
            shutil.copyfile(champion_generator, promoted / "pr-description.md")
            shutil.copyfile(champion_skill, promoted / "SKILL.md")
            promotion["status"] = "promoted-to-run-artifact"
            promotion["note"] = (
                "Promotion never overwrites tracked files; inspect the run artifact before adoption."
            )
    write_json(output / "promotion.json", promotion)
    _write_artifact_identity(
        output / "promotion.json", output / "promotion.identity.json"
    )
    return {"summaries": summaries, "test": test_summary, "promotion": promotion}
