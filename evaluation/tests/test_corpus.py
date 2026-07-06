from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dispatches_eval.corpus import (
    _revalidation_case_identity,
    load_capture_recipes,
    revalidate_public_corpus,
)
from dispatches_eval.util import (
    EvaluationError,
    sha256_file,
    sha256_tree,
    write_json,
)


class CorpusRecipeTests(unittest.TestCase):
    def test_tracked_capture_recipes_are_complete_and_unique(self) -> None:
        corpus = Path(__file__).parents[1] / "corpus"
        path = corpus / "capture-recipes.json"
        recipes = load_capture_recipes(path)
        self.assertEqual(len(recipes), 10)
        self.assertEqual(len({recipe["repository"] for recipe in recipes}), 8)
        selection = json.loads(
            (corpus / "public-2024.json").read_text(encoding="utf-8")
        )
        selected = {case["id"]: case for case in selection["cases"]}
        self.assertEqual({recipe["id"] for recipe in recipes}, set(selected))
        self.assertEqual(
            {
                split: sum(case["split"] == split for case in selected.values())
                for split in ("train", "development", "test")
            },
            {"train": 4, "development": 2, "test": 4},
        )
        for recipe in recipes:
            case = selected[recipe["id"]]
            self.assertEqual(recipe["repository"], case["repository"])
            self.assertEqual(recipe["pullRequest"], case["pullRequest"])
            self.assertLess(case["mergedAt"], "2025-01-01T00:00:00Z")

    def test_duplicate_recipe_ids_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(__file__).parents[1] / "corpus" / "capture-recipes.json"
            value = json.loads(source.read_text(encoding="utf-8"))
            value["cases"][1]["id"] = value["cases"][0]["id"]
            path = Path(directory) / "recipes.json"
            path.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(EvaluationError, "duplicated"):
                load_capture_recipes(path)

    def test_expansion_adds_ten_unseen_cases_with_fresh_test_repositories(self) -> None:
        corpus = Path(__file__).parents[1] / "corpus"
        original_recipes = load_capture_recipes(corpus / "capture-recipes.json")
        expansion_recipes = load_capture_recipes(
            corpus / "capture-recipes-expansion.json"
        )
        original_selection = json.loads(
            (corpus / "public-2024.json").read_text(encoding="utf-8")
        )
        expansion_selection = json.loads(
            (corpus / "public-2024-expansion.json").read_text(encoding="utf-8")
        )
        original_ids = {case["id"] for case in original_recipes}
        expansion_ids = {case["id"] for case in expansion_recipes}
        self.assertEqual(len(original_ids), 10)
        self.assertEqual(len(expansion_ids), 10)
        self.assertTrue(original_ids.isdisjoint(expansion_ids))
        selected = {case["id"]: case for case in expansion_selection["cases"]}
        self.assertEqual(expansion_ids, set(selected))
        self.assertEqual(
            {
                split: sum(case["split"] == split for case in selected.values())
                for split in ("train", "development", "test")
            },
            {"train": 0, "development": 3, "test": 7},
        )
        old_repositories = {case["repository"] for case in original_selection["cases"]}
        test_repositories = {
            case["repository"]
            for case in expansion_selection["cases"]
            if case["split"] == "test"
        }
        self.assertTrue(old_repositories.isdisjoint(test_repositories))
        for case in expansion_selection["cases"]:
            self.assertLess(case["mergedAt"], "2025-01-01T00:00:00Z")

    def test_validation_recipes_do_not_depend_only_on_patch_specific_test_names(
        self,
    ) -> None:
        corpus = Path(__file__).parents[1] / "corpus"
        recipes = {
            recipe["id"]: recipe
            for path in (
                corpus / "capture-recipes.json",
                corpus / "capture-recipes-expansion.json",
            )
            for recipe in load_capture_recipes(path)
        }

        self.assertTrue(
            any(
                "cargo test --offline --locked remove" in command
                for command in recipes["prefix-dev-pixi-pr-602"]["validationCommands"]
            )
        )
        for case_id in ("casey-just-pr-1704", "casey-just-pr-1822"):
            self.assertIn(
                "cargo test --offline --locked --lib",
                recipes[case_id]["validationCommands"],
            )
        self.assertEqual(
            recipes["sqlfluff-sqlfluff-pr-6239"]["validationCommands"],
            [
                "PYTHONPATH=src:.pr-replay-cache/python python3 -m pytest "
                "test/rules/yaml_test_cases_test.py"
            ],
        )
        self.assertEqual(
            recipes["pallets-click-pr-2811"]["validationCommands"],
            [
                "PYTHONPATH=src:.pr-replay-cache/python python3 -m pytest "
                "tests/test_commands.py"
            ],
        )
        self.assertEqual(
            recipes["pytest-dev-pytest-pr-12168"]["validationCommands"],
            [
                "SETUPTOOLS_SCM_PRETEND_VERSION_FOR_PYTEST=8.2.0 "
                "PYTHONPATH=src:.pr-replay-cache/python python3 -m pytest "
                "testing/test_cacheprovider.py"
            ],
        )
        pixi_tree_commands = recipes["prefix-dev-pixi-pr-1069"]["validationCommands"]
        self.assertTrue(
            any("/tmp/pr-replay-tree-" in command for command in pixi_tree_commands)
        )
        self.assertFalse(
            any("> .pr-replay-" in command for command in pixi_tree_commands)
        )

    def test_revalidation_reuse_is_bound_to_capture_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "bundle.json").write_text(
                json.dumps({"schemaVersion": 1, "id": "case-1"}),
                encoding="utf-8",
            )
            (bundle / "accepted.patch").write_text("patch\n", encoding="utf-8")
            entry = {
                "id": "case-1",
                "bundle": str(bundle),
                "bundleJsonSha256": sha256_file(bundle / "bundle.json"),
                "bundleTreeSha256": sha256_tree(bundle),
            }
            capture = root / "capture.json"
            capture.write_text(
                json.dumps({"schemaVersion": 1, "cases": [entry]}),
                encoding="utf-8",
            )
            output = root / "revalidation"
            result = output / "case-1" / "revalidation.json"
            result.parent.mkdir(parents=True)
            result.write_text(
                json.dumps({"bundleId": "case-1", "passed": True}),
                encoding="utf-8",
            )
            runner_identity = {
                "prReplayCommit": "commit",
                "prReplayStatusSha256": "status",
                "containerImage": "image",
                "containerImageId": "image-id",
            }
            identity = _revalidation_case_identity(
                entry=entry,
                capture_manifest_sha256=sha256_file(capture),
                runner_identity=runner_identity,
            )
            write_json(
                output / "case-1" / "identity.json",
                {**identity, "resultSha256": sha256_file(result)},
            )
            pr_replay = root / "pr-replay"
            pr_replay.mkdir()
            with (
                patch("dispatches_eval.corpus._bun_executable", return_value="bun"),
                patch(
                    "dispatches_eval.corpus._revalidation_runner_identity",
                    return_value=runner_identity,
                ),
            ):
                summary = revalidate_public_corpus(
                    capture_manifest=capture,
                    pr_replay_root=pr_replay,
                    prepared_root=root / "prepared",
                    output=output,
                    container_image="image",
                    concurrency=1,
                )
                self.assertTrue(summary["cases"][0]["passed"])
                capture.write_text(
                    json.dumps(
                        {"schemaVersion": 1, "description": "changed", "cases": [entry]}
                    ),
                    encoding="utf-8",
                )
                with self.assertRaisesRegex(EvaluationError, "identity changed"):
                    revalidate_public_corpus(
                        capture_manifest=capture,
                        pr_replay_root=pr_replay,
                        prepared_root=root / "prepared",
                        output=output,
                        container_image="image",
                        concurrency=1,
                    )


if __name__ == "__main__":
    unittest.main()
