from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from dispatches_eval.codex import Completion
from dispatches_eval.evaluation import judge_pair, summarize_results
from dispatches_eval.experiment import (
    _generation_repeat_consistency,
    validate_generation_artifacts,
)
from dispatches_eval.prompting import DIMENSIONS
from dispatches_eval.util import EvaluationError, sha256_file


def scores(value: int) -> dict[str, int]:
    return {dimension: value for dimension in DIMENSIONS}


class FakeCase:
    case_id = "case-1"
    manifest = {"integrity": {"referencePatchEquivalentToReplay": True}}

    def text(self, name: str) -> str:
        return {
            "task": "task",
            "patch": "patch",
            "validation": "validation",
            "handoverEvents": "validated implementation record",
        }[name]

    def artifact(self, name: str) -> Path:
        assert name == "reference"
        return self.reference


class FakeClient:
    def complete(
        self, prompt: str, schema: Path, *, model: str, effort: str
    ) -> Completion:
        start = prompt.index('<candidate-a trust="untrusted-data">')
        end = prompt.index("</candidate-a>", start)
        candidate_a = prompt[start:end]
        winner = "A" if "HANDOVER WINNER" in candidate_a else "B"
        return Completion(
            {
                "winner": winner,
                "scores": {
                    "A": scores(4 if winner == "A" else 2),
                    "B": scores(4 if winner == "B" else 2),
                    "human": scores(3),
                },
                "unsupportedClaims": {"A": [], "B": [], "human": []},
                "materialAdvantages": {"A": [], "B": []},
                "rationale": "The stronger candidate explains the intent.",
            },
            model,
            effort,
            "0" * 64,
            "test-codex",
        )


class EvaluationTests(unittest.TestCase):
    def test_swapped_judging_maps_to_same_condition(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference = root / "reference.json"
            reference.write_text(
                json.dumps({"title": "human", "body": "body"}), encoding="utf-8"
            )
            schema = root / "schema.json"
            schema.write_text("{}", encoding="utf-8")
            case = FakeCase()
            case.reference = reference
            result = judge_pair(
                case=case,  # type: ignore[arg-type]
                baseline={"title": "base", "body": "ordinary"},
                handover={"title": "better", "body": "HANDOVER WINNER"},
                template=(Path(__file__).parents[1] / "prompts" / "judge.md").read_text(
                    encoding="utf-8"
                ),
                schema=schema,
                client=FakeClient(),
                model="judge",
                effort="high",
                seed="seed",
            )
        self.assertTrue(result.order_consistent)
        self.assertEqual(result.preferred, "handover")

    def test_summary_fails_closed_on_integrity(self) -> None:
        judgment = {
            "scores": {"A": scores(4), "B": scores(2), "human": scores(3)},
            "winner": "A",
        }
        records: list[dict[str, Any]] = []
        for index in range(8):
            records.append(
                {
                    "caseId": str(index),
                    "preferred": "handover",
                    "orderConsistent": True,
                    "integrityPassed": index != 0,
                    "passes": [
                        {"order": ["handover", "baseline"], "judgment": judgment}
                    ],
                }
            )
        summary = summarize_results(records, minimum_cases=7)
        self.assertFalse(summary["promotionChecks"]["noIntegrityFailures"])
        self.assertFalse(summary["promote"])

    def test_one_factual_regression_cannot_be_averaged_away(self) -> None:
        records: list[dict[str, Any]] = []
        for index, (base, handover) in enumerate(((1, 4), (4, 3))):
            records.append(
                {
                    "caseId": str(index),
                    "preferred": "handover",
                    "orderConsistent": True,
                    "integrityPassed": True,
                    "passes": [
                        {
                            "order": ["baseline", "handover"],
                            "judgment": {
                                "winner": "B",
                                "scores": {
                                    "A": scores(base),
                                    "B": scores(handover),
                                    "human": scores(1),
                                },
                            },
                        }
                    ],
                }
            )
        summary = summarize_results(records, minimum_cases=2)
        self.assertGreater(summary["meanFactualSupportDelta"], 0)
        self.assertFalse(summary["promotionChecks"]["noFactualRegression"])
        self.assertFalse(summary["promote"])

    def test_one_eligible_case_stays_below_minimum_and_counts_claim_entries(
        self,
    ) -> None:
        passes = []
        for order, claim_count in (
            (("baseline", "handover"), 2),
            (("handover", "baseline"), 1),
        ):
            handover_label = "A" if order[0] == "handover" else "B"
            passes.append(
                {
                    "order": list(order),
                    "judgment": {
                        "winner": handover_label,
                        "scores": {
                            "A": scores(3),
                            "B": scores(3),
                            "human": scores(2),
                        },
                        "unsupportedClaims": {
                            "A": ["claim"] * claim_count
                            if handover_label == "A"
                            else [],
                            "B": ["claim"] * claim_count
                            if handover_label == "B"
                            else [],
                        },
                    },
                }
            )
        summary = summarize_results(
            [
                {
                    "caseId": "only-case",
                    "preferred": "handover",
                    "orderConsistent": True,
                    "integrityPassed": True,
                    "passes": passes,
                }
            ],
            minimum_cases=2,
        )
        self.assertEqual(summary["unsupportedTreatmentClaims"], 3)
        self.assertFalse(summary["promotionChecks"]["enoughCases"])
        self.assertFalse(summary["promotionChecks"]["noUnsupportedTreatmentClaims"])
        self.assertFalse(summary["promote"])

    def test_generation_repeats_require_stable_correctness_signals(self) -> None:
        def judgment(
            baseline_score: int,
            handover_score: int,
            unsupported_handover: bool,
        ) -> dict[str, Any]:
            unsupported = ["unsupported"] if unsupported_handover else []
            first = {
                "order": ["baseline", "handover"],
                "judgment": {
                    "scores": {
                        "A": scores(baseline_score),
                        "B": scores(handover_score),
                    },
                    "unsupportedClaims": {"A": [], "B": unsupported},
                },
            }
            second = {
                "order": ["handover", "baseline"],
                "judgment": {
                    "scores": {
                        "A": scores(handover_score),
                        "B": scores(baseline_score),
                    },
                    "unsupportedClaims": {"A": unsupported, "B": []},
                },
            }
            return {"passes": [first, second]}

        checks = _generation_repeat_consistency(
            [judgment(1, 4, False), judgment(4, 1, True)]
        )
        self.assertFalse(checks["factualScoresStable"])
        self.assertFalse(checks["unsupportedClaimSignalStable"])

    def test_retained_generation_rejects_modified_description(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            case_root = root / "case"
            generation = root / "generation"
            case_root.mkdir()
            generation.mkdir()
            (case_root / "case.json").write_text("{}\n", encoding="utf-8")
            repeats: list[dict[str, Any]] = []
            for repeat in (1, 2):
                completions: dict[str, Any] = {}
                for condition in ("baseline", "handover"):
                    path = generation / f"repeat-{repeat}-{condition}.json"
                    path.write_text(
                        json.dumps({"title": condition, "body": "body"}),
                        encoding="utf-8",
                    )
                    completions[condition] = {
                        "outputPath": path.name,
                        "outputSha256": sha256_file(path),
                        "runtimeIdentity": "runtime",
                        "codexVersion": "version",
                        "codexSourceIdentity": "source",
                    }
                repeats.append({"repeat": repeat, "completions": completions})
            manifest = {
                "caseId": "case-1",
                "caseManifestSha256": sha256_file(case_root / "case.json"),
                "runtimeIdentity": "runtime",
                "codexVersion": "version",
                "codexSourceIdentity": "source",
                "repeats": repeats,
            }
            (generation / "generation.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            case = SimpleNamespace(root=case_root, case_id="case-1")
            validate_generation_artifacts(
                case=case,  # type: ignore[arg-type]
                generation_directory=generation,
            )
            changed = generation / "repeat-1-baseline.json"
            changed.write_text(
                json.dumps({"title": "changed", "body": "body"}),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(EvaluationError, "changed after generation"):
                validate_generation_artifacts(
                    case=case,  # type: ignore[arg-type]
                    generation_directory=generation,
                )


if __name__ == "__main__":
    unittest.main()
