from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dispatches_eval.codex import Completion
from dispatches_eval.loop import (
    _load_config,
    _require_artifact_identity,
    _selection_pool,
    _write_artifact_identity,
    run_optimization_loop,
)
from dispatches_eval.util import EvaluationError, sha256_tree


class NoInferenceClient:
    container_image = "pr-replay-runtime:latest"

    def runtime_identity(self) -> str:
        return "test-runtime"

    def complete(self, *args: object, **kwargs: object) -> object:
        raise AssertionError("inference is not expected in this one-iteration fixture")


class ProposalClient(NoInferenceClient):
    def complete(self, *args: object, **kwargs: object) -> Completion:
        generator = (
            "Write a concise reviewer-facing pull request description from the "
            "authorized evidence. Keep claims factual and disclose validation gaps.\n\n"
            "{{COMMON_INPUTS}}\n\n{{OPTIONAL_PROVENANCE}}\n"
        )
        skill = (
            "---\nname: dispatches\n"
            "description: Preserve reviewable implementation evidence during work.\n"
            "---\n\nRead `references/protocol.md` before work. Record concise, "
            "observed implementation decisions and final validation evidence.\n"
        )
        return Completion(
            {
                "generatorPrompt": generator,
                "skill": skill,
                "changeSummary": "Preserve exact validation evidence.",
            },
            str(kwargs["model"]),
            str(kwargs["effort"]),
            "0" * 64,
            "test-codex",
            "test-runtime",
        )


REPLAY_IDENTITY = {
    "skillSha256": "skill",
    "referencesTreeSha256": "references",
    "workerInstructionSuffixSha256": "suffix",
    "sourceBundleTreeSha256": "bundle",
    "prReplayCommit": "commit",
    "prReplayStatusSha256": "status",
    "prReplayDirty": False,
    "handoverRef": "ref",
    "workerModel": "worker",
    "supervisorModel": "supervisor",
    "workerEffort": "high",
    "supervisorEffort": "high",
    "maxTurns": 8,
    "trial": 1,
    "workerContainerImage": "image",
    "workerContainerImageId": "image-id",
}


class LoopTests(unittest.TestCase):
    def _fixture(self, root: Path) -> Path:
        references = root / "references"
        references.mkdir()
        (references / "protocol.md").write_text("protocol\n", encoding="utf-8")
        REPLAY_IDENTITY["referencesTreeSha256"] = sha256_tree(references)
        for name, value in (
            ("generator.md", "{{COMMON_INPUTS}}\n{{OPTIONAL_PROVENANCE}}\n"),
            (
                "SKILL.md",
                "---\nname: dispatches\ndescription: Always use.\n---\nreferences/protocol.md\n",
            ),
            ("schema.json", "{}\n"),
            ("judge.md", "judge\n"),
            ("optimizer.md", "optimize\n"),
        ):
            (root / name).write_text(value, encoding="utf-8")
        config = {
            "schemaVersion": 1,
            "prReplayRoot": "pr-replay",
            "preparedRoot": "prepared",
            "references": "references",
            "initialGenerator": "generator.md",
            "initialSkill": "SKILL.md",
            "descriptionSchema": "schema.json",
            "judgmentSchema": "schema.json",
            "candidateSchema": "schema.json",
            "judgePrompt": "judge.md",
            "optimizerPrompt": "optimizer.md",
            "models": {},
            "iterations": 2,
            "minimumEligibleTrainingCases": 1,
            "cases": [
                {"id": "train", "split": "train", "bundle": "train-bundle"},
                {"id": "development", "split": "development", "bundle": "dev-bundle"},
                {"id": "test", "split": "test", "bundle": "test-bundle"},
            ],
        }
        path = root / "config.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        return path

    def test_zero_eligible_training_cases_remain_diagnostic(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self._fixture(root)
            value = json.loads(config.read_text(encoding="utf-8"))
            value["iterations"] = 1
            config.write_text(json.dumps(value), encoding="utf-8")
            with (
                patch(
                    "dispatches_eval.loop.run_replay_and_export",
                    side_effect=EvaluationError("worker instruction blocked ledger"),
                ),
                patch(
                    "dispatches_eval.loop.replay_source_identity",
                    return_value=REPLAY_IDENTITY,
                ),
            ):
                result = run_optimization_loop(
                    config_path=config,
                    output=root / "run",
                    client=NoInferenceClient(),  # type: ignore[arg-type]
                )
            self.assertEqual(len(result["summaries"]), 1)
            self.assertIn("optimizerDiagnosticWarning", result["summaries"][0])
            self.assertEqual(
                result["promotion"]["status"], "champion-rejected-on-development"
            )
            self.assertEqual(
                result["promotion"]["selectionMode"],
                "diagnostic-ineligible-development",
            )
            self.assertIsNotNone(result["test"])

    def test_effective_iteration_count_is_sealed_before_locked_test(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self._fixture(root)
            value = json.loads(config.read_text(encoding="utf-8"))
            value["iterations"] = 1
            config.write_text(json.dumps(value), encoding="utf-8")
            with (
                patch(
                    "dispatches_eval.loop.run_replay_and_export",
                    side_effect=EvaluationError("diagnostic replay failure"),
                ),
                patch(
                    "dispatches_eval.loop.replay_source_identity",
                    return_value=REPLAY_IDENTITY,
                ),
            ):
                run_optimization_loop(
                    config_path=config,
                    output=root / "run",
                    client=NoInferenceClient(),  # type: ignore[arg-type]
                )
            with self.assertRaisesRegex(EvaluationError, "effectiveIterations"):
                run_optimization_loop(
                    config_path=config,
                    output=root / "run",
                    client=NoInferenceClient(),  # type: ignore[arg-type]
                    iterations_override=2,
                )

    def test_terminal_replay_error_rejects_modified_diagnostic(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self._fixture(root)
            value = json.loads(config.read_text(encoding="utf-8"))
            value["iterations"] = 1
            config.write_text(json.dumps(value), encoding="utf-8")
            output = root / "run"
            with (
                patch(
                    "dispatches_eval.loop.run_replay_and_export",
                    side_effect=EvaluationError("diagnostic replay failure"),
                ),
                patch(
                    "dispatches_eval.loop.replay_source_identity",
                    return_value=REPLAY_IDENTITY,
                ),
            ):
                run_optimization_loop(
                    config_path=config,
                    output=output,
                    client=NoInferenceClient(),  # type: ignore[arg-type]
                )
            result = next((output / "iteration-000" / "cases").glob("*/judgment.json"))
            retained = json.loads(result.read_text(encoding="utf-8"))
            retained["replayError"] = "changed diagnostic"
            result.write_text(json.dumps(retained), encoding="utf-8")
            with (
                patch(
                    "dispatches_eval.loop.replay_source_identity",
                    return_value=REPLAY_IDENTITY,
                ),
                self.assertRaisesRegex(EvaluationError, "artifactSha256"),
            ):
                run_optimization_loop(
                    config_path=config,
                    output=output,
                    client=NoInferenceClient(),  # type: ignore[arg-type]
                )

    def test_locked_resume_rejects_modified_iteration_summary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self._fixture(root)
            value = json.loads(config.read_text(encoding="utf-8"))
            value["iterations"] = 1
            config.write_text(json.dumps(value), encoding="utf-8")
            output = root / "run"
            with (
                patch(
                    "dispatches_eval.loop.run_replay_and_export",
                    side_effect=EvaluationError("diagnostic replay failure"),
                ),
                patch(
                    "dispatches_eval.loop.replay_source_identity",
                    return_value=REPLAY_IDENTITY,
                ),
            ):
                run_optimization_loop(
                    config_path=config,
                    output=output,
                    client=NoInferenceClient(),  # type: ignore[arg-type]
                )
            summary = output / "iteration-000" / "summary.json"
            retained = json.loads(summary.read_text(encoding="utf-8"))
            retained["promotionEligible"] = True
            summary.write_text(json.dumps(retained), encoding="utf-8")
            with (
                patch(
                    "dispatches_eval.loop.replay_source_identity",
                    return_value=REPLAY_IDENTITY,
                ),
                self.assertRaisesRegex(EvaluationError, "artifactSha256"),
            ):
                run_optimization_loop(
                    config_path=config,
                    output=output,
                    client=NoInferenceClient(),  # type: ignore[arg-type]
                )

    def test_locked_test_resume_does_not_rerun_optimization(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self._fixture(root)
            value = json.loads(config.read_text(encoding="utf-8"))
            value["iterations"] = 1
            config.write_text(json.dumps(value), encoding="utf-8")
            output = root / "run"
            with (
                patch(
                    "dispatches_eval.loop.run_replay_and_export",
                    side_effect=EvaluationError("diagnostic replay failure"),
                ),
                patch(
                    "dispatches_eval.loop.replay_source_identity",
                    return_value=REPLAY_IDENTITY,
                ),
            ):
                run_optimization_loop(
                    config_path=config,
                    output=output,
                    client=NoInferenceClient(),  # type: ignore[arg-type]
                )
            with (
                patch(
                    "dispatches_eval.loop.run_replay_and_export",
                    side_effect=AssertionError("optimization replayed after test lock"),
                ),
                patch(
                    "dispatches_eval.loop.replay_source_identity",
                    return_value=REPLAY_IDENTITY,
                ),
            ):
                resumed = run_optimization_loop(
                    config_path=config,
                    output=output,
                    client=NoInferenceClient(),  # type: ignore[arg-type]
                )
            self.assertIsNotNone(resumed["test"])

    def test_locked_resume_rejects_modified_optimizer_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self._fixture(root)
            output = root / "run"
            with (
                patch(
                    "dispatches_eval.loop.run_replay_and_export",
                    side_effect=EvaluationError("diagnostic replay failure"),
                ),
                patch(
                    "dispatches_eval.loop.replay_source_identity",
                    return_value=REPLAY_IDENTITY,
                ),
            ):
                run_optimization_loop(
                    config_path=config,
                    output=output,
                    client=ProposalClient(),  # type: ignore[arg-type]
                )
            proposal = output / "iteration-000" / "proposal" / "pr-description.md"
            proposal.write_text(
                proposal.read_text(encoding="utf-8") + "\nChanged after proposal.\n",
                encoding="utf-8",
            )
            with (
                patch(
                    "dispatches_eval.loop.run_replay_and_export",
                    side_effect=AssertionError("unexpected replay"),
                ),
                patch(
                    "dispatches_eval.loop.replay_source_identity",
                    return_value=REPLAY_IDENTITY,
                ),
                self.assertRaisesRegex(EvaluationError, "generatorSha256"),
            ):
                run_optimization_loop(
                    config_path=config,
                    output=output,
                    client=ProposalClient(),  # type: ignore[arg-type]
                )

    def test_duplicate_case_ids_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self._fixture(root)
            value = json.loads(config.read_text(encoding="utf-8"))
            value["cases"][1]["id"] = "train"
            config.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(EvaluationError, "Duplicate case id"):
                _load_config(config)

    def test_artifact_identity_rejects_modified_judgment(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            judgment = root / "judgment.json"
            identity = root / "judgment.identity.json"
            judgment.write_text("{}\n", encoding="utf-8")
            _write_artifact_identity(judgment, identity)
            _require_artifact_identity(judgment, identity, "judgment")
            judgment.write_text('{"changed": true}\n', encoding="utf-8")
            with self.assertRaisesRegex(EvaluationError, "artifactSha256"):
                _require_artifact_identity(judgment, identity, "judgment")

    def test_subminimum_training_can_select_only_diagnostic_champion(self) -> None:
        summary = {
            "iteration": 0,
            "train": {"eligibleCases": 2},
            "development": {"eligibleCases": 2},
            "baselineNonRegression": True,
        }
        pool, mode = _selection_pool(
            [summary], training_minimum=3, development_minimum=2
        )
        self.assertEqual(pool, [summary])
        self.assertEqual(mode, "diagnostic-subminimum-training")

    def test_zero_eligible_training_can_select_only_diagnostic_champion(self) -> None:
        summary = {
            "iteration": 0,
            "train": {"eligibleCases": 0},
            "development": {"eligibleCases": 2},
            "baselineNonRegression": True,
        }
        pool, mode = _selection_pool(
            [summary], training_minimum=3, development_minimum=2
        )
        self.assertEqual(pool, [summary])
        self.assertEqual(mode, "diagnostic-subminimum-training")

    def test_zero_eligible_development_still_selects_diagnostic_champion(self) -> None:
        summaries = [
            {
                "iteration": 0,
                "train": {"eligibleCases": 0},
                "development": {"eligibleCases": 0},
                "baselineNonRegression": True,
            },
            {
                "iteration": 1,
                "train": {"eligibleCases": 0},
                "development": {"eligibleCases": 0},
                "baselineNonRegression": False,
            },
        ]
        pool, mode = _selection_pool(
            summaries, training_minimum=3, development_minimum=2
        )
        self.assertEqual(pool, summaries)
        self.assertEqual(mode, "diagnostic-ineligible-development")


if __name__ == "__main__":
    unittest.main()
